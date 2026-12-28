"""Tests for scheduled-sync failure handling."""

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
