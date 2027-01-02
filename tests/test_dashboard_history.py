"""Exercise the actual SQLite migration with synthetic scheduled observations."""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from src.activity_history import ActivityGap, ActivityHistory
from src.dashboard.database import open_database
from src.dashboard.import_history import import_history
from src.portfolio import AccountInfo, PortfolioSummary
from tests.test_activity_history import NOW, START, client, posting


def test_reopen_incremental_replay_and_disputed_days(journal, tmp_path):
    number = "0007"
    source = client(number)
    row = posting(
        "-10.25",
        currency="USD",
        symbolId=2**64 - 1,
        type="Trades",
        action="Buy",
        quantity=1,
        price="10.25",
        grossAmount="-10.25",
        tradeDate=(NOW - timedelta(days=5)).isoformat(),
        settlementDate=(NOW - timedelta(days=4)).isoformat(),
    )
    source.get_activities.return_value = [row, row]
    journal.collect([source], START, NOW)
    portfolio = PortfolioSummary(
        [
            AccountInfo(
                number,
                "Margin",
                "Individual",
                "Sample",
                cash_cad=20,
                cash_observed_at=NOW,
            )
        ],
        {},
        total_value_cad=20,
    )
    journal.record_valuation(portfolio, 1.35, {}, NOW)
    initial = ActivityHistory(journal.path)
    path = tmp_path / "history.sqlite"
    engine = open_database(path)
    try:
        first = import_history(engine, initial)
        assert (first.accounts, first.reads, first.activities, first.valuations) == (
            1,
            1,
            2,
            1,
        )
    finally:
        engine.dispose()

    engine = open_database(path)
    try:
        assert import_history(engine, initial).added == 0
        source.get_activities.return_value = []
        with pytest.raises(ActivityGap):
            journal.collect([source], START, NOW + timedelta(hours=1))
        disputed = import_history(engine, journal)
        assert (disputed.added, disputed.activities, disputed.disputed_days) == (
            1,
            2,
            1,
        )
        with engine.connect() as db:
            dates = db.execute(
                text(
                    "SELECT DISTINCT date(trade_at), date(settlement_at), date(posted_at), broker_day FROM current_activity"
                )
            ).one()
            assert dates == ("2027-03-14", "2027-03-15", "2027-03-19", "2027-03-19")
            assert db.execute(
                text(
                    "SELECT number, value_cad FROM broker_account b JOIN account_valuation v ON b.id=v.account_id"
                )
            ).one() == (number, "20.0")
            assert (
                db.execute(
                    text(
                        "SELECT disputed, currency, symbol_id, net FROM current_activity"
                    )
                ).all()
                == [(1, "USD", str(2**64 - 1), "-10.25")] * 2
            )

        source.get_activities.return_value = [row, posting("0.01"), row]
        journal.collect([source], START, NOW + timedelta(hours=2))
        restored = import_history(engine, journal)
        assert (restored.activities, restored.disputed_days) == (3, 0)
        with engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM day_revision")) == 3
            assert list(
                map(
                    Decimal,
                    db.scalars(
                        text("SELECT net FROM current_activity ORDER BY ordinal")
                    ),
                )
            ) == [Decimal("-10.25"), Decimal("0.01"), Decimal("-10.25")]
        with pytest.raises(ValueError, match="shorter"):
            import_history(engine, initial)
        with engine.begin() as db:
            db.execute(text("UPDATE activity SET net = '0' WHERE ordinal = 1"))
        with pytest.raises(ValueError, match="reconcile"):
            import_history(engine, journal)
    finally:
        engine.dispose()


def test_failure_rolls_back_reads_and_checkpoint(journal, monkeypatch):
    broker = client("001", "002")
    journal.collect([broker], START, NOW)
    engine = open_database()
    try:
        events = list(journal.events())
        invalid = {**events[-1], "changes": {"2020-01-01": [posting()]}}
        with monkeypatch.context() as patch:
            patch.setattr(journal, "events", lambda: iter([events[0], invalid]))
            with pytest.raises(ValueError, match="outside"):
                import_history(engine, journal)
        with engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM activity_read")) == 0
            assert db.scalar(text("SELECT count(*) FROM journal_checkpoint")) == 0
        assert import_history(engine, journal).added == 2
        with monkeypatch.context() as patch:
            patch.setattr(journal, "events", lambda: reversed(events))
            with pytest.raises(ValueError, match="changed"):
                import_history(engine, journal)
    finally:
        engine.dispose()
