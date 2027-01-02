"""Replay synthetic Questrade observations without private state or network access."""

import json
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from unittest.mock import Mock

import pytest
import requests

from src import activity_history as history
from src.broker_cash import BROKER_ZONE
from src.encrypted_state import EncryptedStateError
from src.models import TransferProgress
from src.portfolio import AccountInfo, ExternalBalance, PortfolioSummary, Position
from src.questrade_client import QuestradeRefreshUnavailable

NOW = datetime(2027, 3, 19, 14, tzinfo=BROKER_ZONE)
START = NOW.date() - timedelta(days=29)


def client(*numbers):
    broker = Mock()
    broker.get_accounts.return_value = [{"number": n} for n in numbers]
    broker.get_activities.return_value = []
    return broker


def posting(amount="100.00", **changes):
    stamp = NOW.isoformat()
    return {
        "transactionDate": stamp,
        "tradeDate": stamp,
        "settlementDate": stamp,
        "action": "",
        "type": "Deposits",
        "currency": "CAD",
        "netAmount": amount,
        "quantity": 0,
        "commission": 0,
        "price": 0,
        "grossAmount": 0,
        "symbol": "",
        "symbolId": 0,
        "description": "Transfer",
        **changes,
    }


def test_replay_duplicate_fills_late_posting_and_conflicting_history(journal):
    broker = client("001")
    original = [posting(), posting(100)]
    broker.get_activities.return_value = original
    journal.collect([broker], START, NOW)
    journal = history.ActivityHistory(journal.path)
    assert len(journal.days["001"][NOW.date()]) == 2
    assert NOW.date() not in journal.complete["001"]
    late = posting(
        "-12.50",
        currency="USD",
        type="Trades",
        action="Buy",
        symbolId=23,
        quantity=1,
        transactionDate=NOW.astimezone(UTC).isoformat(),
        extra="not a business field",
    )
    broker.get_activities.return_value = [late, posting("1E+2"), posting()]
    journal.collect([broker], START, NOW + timedelta(hours=1))
    broker.get_activities.return_value.reverse()
    journal.collect([broker], START, NOW + timedelta(hours=2))
    assert json.loads(journal._content.splitlines()[-1])["changes"] == {}
    accepted = journal.days["001"][NOW.date()]
    assert len(accepted) == 3
    assert accepted[0]["netAmount"] == "-12.5" and "extra" not in accepted[0]

    broker.get_activities.return_value = [late, posting()]
    with pytest.raises(RuntimeError, match="1 disputed"):
        journal.collect([broker], START, NOW + timedelta(hours=3))
    restored = history.ActivityHistory(journal.path)
    assert restored.days["001"][NOW.date()] == accepted
    assert restored.conflicts == {("001", NOW.date())}
    broker.get_activities.return_value = original + [late]
    restored.collect([broker], START, NOW + timedelta(days=1))
    assert not restored.conflicts


def test_recheck_trades_executed_before_the_posting_window(journal):
    broker = client("001")
    traded = NOW - timedelta(days=29)
    posted = traded + timedelta(days=1)
    fill = posting(
        "-10",
        type="Trades",
        action="Buy",
        tradeDate=traded.isoformat(),
        transactionDate=posted.isoformat(),
        settlementDate=posted.isoformat(),
    )
    broker.get_activities.return_value = [fill, fill]
    journal.collect([broker], START, NOW)
    # The new window starts on posting day. A partial overlap must not add a third fill.
    later = NOW + timedelta(days=1)
    future = posting(
        type="Trades",
        tradeDate=NOW.isoformat(),
        transactionDate=(later + timedelta(days=2)).isoformat(),
    )
    broker.get_activities.side_effect = [[fill, future], [fill, fill]]
    journal.collect([broker], START, later)
    assert len(journal.days["001"][posted.date()]) == 2
    assert (
        datetime.fromisoformat(broker.get_activities.call_args.args[1]).date()
        == traded.date()
    )
    broker.get_activities.side_effect = [[], [fill]]
    with pytest.raises(history.ActivityGap, match="1 disputed"):
        journal.collect([broker], START, later)
    broker.get_activities.side_effect = [[], [fill, fill]]
    journal.collect([broker], START, later)
    assert not journal.conflicts


def test_backfill_preserves_a_hole_and_crosses_dst(journal):
    broker = client("001")
    first = START - timedelta(days=61)
    broker.get_activities.side_effect = [[], requests.Timeout("private"), [], []]
    with pytest.raises(RuntimeError, match="1 failed"):
        journal.collect([broker], first, NOW)
    windows = [
        tuple(map(datetime.fromisoformat, c.args[1:]))
        for c in broker.get_activities.call_args_list
    ]
    assert len(windows) == 4
    assert windows[0][0].date() == first
    assert windows[-1][0].date() == START
    assert windows[-1][0].utcoffset() == timedelta(hours=-5)
    assert windows[-1][1] == NOW and windows[-1][1].utcoffset() == timedelta(hours=-4)
    for (_, end), (start, _) in pairwise(windows):
        assert end + timedelta(microseconds=1) == start

    retry = client("001")
    replay = history.ActivityHistory(journal.path)
    assert replay.through["001"] == NOW
    assert replay.first_uncovered("001") == windows[1][0].date()
    replay.collect([retry], START, NOW + timedelta(hours=1))
    assert retry.get_activities.call_args_list == [
        broker.get_activities.call_args_list[1],
        (
            ("001", windows[-1][0].isoformat(), (NOW + timedelta(hours=1)).isoformat()),
            {},
        ),
    ]
    assert replay.first_uncovered("001") == NOW.date()


@pytest.mark.parametrize(
    "bad",
    [
        posting("NaN"),
        posting(transactionDate="2027-03-19"),
        posting(transactionDate="2026-01-01T00:00:00-05:00"),
        {},
    ],
)
def test_invalid_activity_fails_only_its_account(journal, bad):
    broker = client("001", "002")
    broker.get_activities.side_effect = [[posting(), bad], []]
    with pytest.raises(RuntimeError, match="1 failed"):
        journal.collect([broker], START, NOW)
    replay = history.ActivityHistory(journal.path)
    assert set(replay.through) == {"002"}
    assert not replay.days["001"]
    assert len(replay.complete["002"]) == 29
    assert max(replay.complete["002"]) == NOW.date() - timedelta(days=1)


def test_missing_and_duplicate_accounts_do_not_advance_coverage(journal):
    broker = client("001", "002")
    journal.collect([broker], START, NOW)
    duplicate = client("001")
    with pytest.raises(ValueError, match="2 failed"):
        journal.collect([duplicate, duplicate], START, NOW + timedelta(hours=2))
    duplicate.get_activities.assert_not_called()
    assert journal.through == {"001": NOW, "002": NOW}


def test_uncertain_rotation_stops_reads_but_keeps_prior_success(journal):
    broker = client("001", "002", "003")
    broker.get_activities.side_effect = [[], QuestradeRefreshUnavailable("stop")]
    with pytest.raises(QuestradeRefreshUnavailable):
        journal.collect([broker], START, NOW)
    assert broker.get_activities.call_count == 2
    assert set(history.ActivityHistory(journal.path).through) == {"001"}


def test_failed_write_cannot_publish_new_coverage(journal, monkeypatch):
    journal.collect([client("001")], START, NOW)
    monkeypatch.setattr(
        history, "write_encrypted_text", Mock(side_effect=EncryptedStateError("write"))
    )
    with pytest.raises(EncryptedStateError):
        journal.collect([client("001")], START, NOW + timedelta(days=1))
    assert history.ActivityHistory(journal.path).through == {"001": NOW}


def test_valuation_counts_positions_and_unreceived_principal_once(journal):
    journal.collect([client("001")], START, NOW)
    account = AccountInfo(
        "001",
        "Margin",
        "Individual",
        "Example",
        cash_cad=20,
        cash_observed_at=NOW,
        positions=[Position("ABC", 7, 2, 80, 40, "USD", "001", "Margin", "Example")],
    )
    portfolio = PortfolioSummary(
        [account],
        {},
        total_value_cad=180,
        external_balances={
            "bank": ExternalBalance(
                50, "2027-03-18", NOW.isoformat(), "Savings", "HISA"
            )
        },
        transfer_progress=[
            TransferProgress(
                "bank", "DEPOSIT", "001", "Margin", "Example", 40, 40, 30, 10
            )
        ],
    )
    journal.record_valuation(portfolio, 1.25, {}, NOW)
    saved = json.loads(journal._content.splitlines()[-1])
    assert saved["accounts"]["001"]["value_cad"] == 120
    assert saved["transfers"][0]["in_transit_cad"] == 10
    portfolio.total_value_cad += 10
    with pytest.raises(ValueError, match="reconcile"):
        journal.record_valuation(portfolio, 1.25, {}, NOW)
    assert history.ActivityHistory(journal.path)._content == journal._content
