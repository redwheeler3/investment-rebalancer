"""Tests for scheduled-sync failure handling."""

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import main
from src.encrypted_state import EncryptedStateError


@pytest.fixture(autouse=True)
def isolated_transfer_state(tmp_path, monkeypatch):
    monkeypatch.setattr("src.transfer_tracking.get_data_dir", lambda: tmp_path / "data")


def _config():
    return (
        [
            {
                "owner_name": "Primary",
                "token_file": "primary.json",
                "account_type_display_overrides": {},
            }
        ],
        {},
        [],
        0.0,
        {},
        0.1,
        {},
        (),
        5000,
        None,
        {},
    )


def test_scheduled_sync_fails_on_encrypted_state_error():
    portfolio = SimpleNamespace(total_value_cad=100.0)
    with (
        patch("main.load_config", return_value=_config()),
        patch("main.prepare_state"),
        patch("main.get_tokens_dir"),
        patch("main.QuestradeClient", return_value=object()),
        patch("main.get_usd_to_cad_rate", return_value=1.35),
        patch("main.build_portfolio", return_value=portfolio),
        patch(
            "main.record_value",
            side_effect=EncryptedStateError("safe encrypted-state failure"),
        ),
        pytest.raises(EncryptedStateError, match="safe encrypted-state failure"),
    ):
        main.run_scheduled_sync()


def test_scheduled_sync_keeps_market_snapshot_best_effort(capsys):
    with (
        patch("main.load_config", return_value=_config()),
        patch("main.prepare_state"),
        patch("main.get_tokens_dir"),
        patch("main.QuestradeClient", return_value=object()),
        patch(
            "main.get_usd_to_cad_rate",
            side_effect=main.MarketRateUnavailable("market unavailable"),
        ),
    ):
        main.run_scheduled_sync()

    output = capsys.readouterr().out
    assert "Could not snapshot portfolio value: market unavailable" in output
    assert "Accuracy:" not in output


@pytest.mark.parametrize("failure", [None, "fx", "activity", "quotes"])
def test_collect_history_keeps_independent_evidence(tmp_path, monkeypatch, failure):
    """A pricing outage cannot lose activity, or an activity gap erase a valuation."""
    config = _config()
    config[1]["ETF"] = 100
    since = datetime.now(main.BROKER_ZONE).date()
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    with (
        patch("main.load_config", return_value=config),
        patch("main.prepare_state"),
        patch("main.get_tokens_dir", return_value=tmp_path),
        patch("main.get_data_dir", return_value=tmp_path),
        patch("main.QuestradeClient") as connect,
        patch("main.get_usd_to_cad_rate", return_value=1.25) as fx,
        patch("src.activity_history.write_encrypted_text") as save,
        patch("main.record_value") as record,
        patch("main.fetch_quotes_for_holdings") as quotes,
    ):
        client = connect.return_value
        client.account_type_display_overrides = {}
        client.get_accounts.return_value = [{"number": "0007", "type": "TFSA"}]
        client.get_activities.return_value = []
        client.get_positions.return_value = []
        client.get_balances.return_value = {
            "perCurrencyBalances": [
                {"currency": "CAD", "cash": 100},
                {"currency": "USD", "cash": 40},
            ]
        }
        if failure == "fx":
            fx.side_effect = main.MarketRateUnavailable("unavailable")
        if failure == "quotes":
            quotes.side_effect = main.requests.Timeout("unavailable")
        if failure == "activity":
            client.get_activities.side_effect = main.requests.Timeout("private data")
            with pytest.raises(main.ActivityGap):
                main.run_scheduled_sync(collect_since=since)
        else:
            main.run_scheduled_sync(collect_since=since)

    connect.assert_called_once()
    path, content = save.call_args.args
    assert path == tmp_path / "dashboard_history.jsonl"
    assert "private data" not in content and "primary.json" not in content
    events = [json.loads(line) for line in content.splitlines()]
    assert events[0]["kind"] == "activity"
    assert events[0]["status"] == ("unavailable" if failure == "activity" else "ok")
    if failure == "fx":
        record.assert_not_called()
        assert len(events) == 1
    else:
        record.assert_called_once()
        quotes.assert_called_once()
        assert (
            events[1]["accounts"]["0007"]["value_cad"] == events[1]["total_cad"] == 150
        )
        assert events[1]["rules"]["targets"] == {"ETF": 100}
        assert events[1]["rules"]["resolved_targets"] == {"ETF": 100}
        assert events[1]["accuracy"] == 0


def test_scheduled_sync_validates_before_rotating_tokens():
    with (
        patch("main.load_config", return_value=_config()),
        patch(
            "main.prepare_state",
            side_effect=EncryptedStateError("plaintext state rejected"),
        ),
        patch("main.QuestradeClient") as client,
        pytest.raises(EncryptedStateError, match="plaintext state rejected"),
    ):
        main.run_scheduled_sync()

    client.assert_not_called()


@pytest.mark.parametrize("scheduled", [False, True])
def test_refresh_500_then_400_stops_before_next_login(scheduled, tmp_path, capsys):
    config = _config()
    accounts = config[0]
    accounts.append(
        {**accounts[0], "owner_name": "Secondary", "token_file": "secondary.json"}
    )
    (tmp_path / "primary.json").touch()
    (tmp_path / "secondary.json").touch()

    with (
        patch("main.load_config", return_value=config),
        patch("main.prepare_state"),
        patch("main.get_tokens_dir", return_value=tmp_path),
        patch(
            "src.questrade_client.read_encrypted_json",
            return_value={"refresh_token": "primary-fixture"},
        ) as read_token,
        patch(
            "src.questrade_client.requests.post",
            side_effect=[
                SimpleNamespace(status_code=500, headers={}),
                SimpleNamespace(status_code=400, headers={}),
            ],
        ) as post,
        patch("src.questrade_client.time.sleep"),
        pytest.raises(SystemExit) as exc_info,
    ):
        if scheduled:
            main.run_scheduled_sync()
        else:
            main._connect_clients(accounts)

    assert exc_info.value.code == 1
    read_token.assert_called_once_with(tmp_path / "primary.json")
    assert post.call_count == 2
    assert (
        "Stopping token refresh for this run to protect other logins"
        in capsys.readouterr().out
    )


def test_interactive_connection_fails_closed_when_one_account_fails(tmp_path, capsys):
    accounts = [
        {
            "owner_name": "Jeff",
            "token_file": "jeff.json",
            "account_type_display_overrides": {},
        },
        {
            "owner_name": "Eunee",
            "token_file": "eunee.json",
            "account_type_display_overrides": {},
        },
    ]
    for filename in ("jeff.json", "eunee.json"):
        (tmp_path / filename).write_text("encrypted placeholder")

    with (
        patch("main.get_tokens_dir", return_value=Path(tmp_path)),
        patch(
            "main.QuestradeClient",
            side_effect=[object(), RuntimeError("temporary failure")],
        ) as client,
        pytest.raises(SystemExit) as exc_info,
    ):
        main._connect_clients(accounts)

    assert exc_info.value.code == 1
    assert client.call_count == 2
    output = capsys.readouterr().out
    assert "Jeff connected" in output
    assert "Eunee connection failed" in output
    assert "requires every configured Questrade account" in output
    assert "No portfolio state was evaluated" in output


def test_partial_connection_stops_before_portfolio_or_tactical_evaluation(tmp_path):
    accounts = [
        {
            "owner_name": "Jeff",
            "token_file": "jeff.json",
            "account_type_display_overrides": {},
        },
        {
            "owner_name": "Eunee",
            "token_file": "eunee.json",
            "account_type_display_overrides": {},
        },
    ]
    for filename in ("jeff.json", "eunee.json"):
        (tmp_path / filename).write_text("encrypted placeholder")

    config = (accounts, {}, [], 0.0, {}, 1.0, {}, (), 5000, object(), {})
    with (
        patch("main.load_config", return_value=config),
        patch("main.get_tokens_dir", return_value=Path(tmp_path)),
        patch(
            "main.QuestradeClient",
            side_effect=[object(), RuntimeError("temporary failure")],
        ),
        patch("main.prepare_state"),
        patch("main._fetch_dlr_quotes") as fetch_rate,
        patch("main._build_priced_portfolio") as build_portfolio,
        patch("main.evaluate_tactical_posture") as evaluate_tactical,
        pytest.raises(SystemExit),
    ):
        main.run_rebalancer()

    fetch_rate.assert_not_called()
    build_portfolio.assert_not_called()
    evaluate_tactical.assert_not_called()


def test_interactive_connection_fails_closed_when_token_file_is_missing(
    tmp_path, capsys
):
    accounts = [
        {
            "owner_name": "Jeff",
            "token_file": "missing.json",
            "account_type_display_overrides": {},
        }
    ]

    with (
        patch("main.get_tokens_dir", return_value=Path(tmp_path)),
        patch("main.QuestradeClient") as client,
        pytest.raises(SystemExit) as exc_info,
    ):
        main._connect_clients(accounts)

    assert exc_info.value.code == 1
    client.assert_not_called()
    output = capsys.readouterr().out
    assert "token file not found" in output
    assert "No portfolio state was evaluated" in output
