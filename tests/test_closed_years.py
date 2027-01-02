"""Historical performance is independent of broker collection and planner state."""

from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from src.dashboard.activity_exports import HEADERS, seed_activities
from src.dashboard.closed_years import (
    AccountHistory,
    historical_result,
    load_history,
    seed_history,
)
from src.dashboard.database import open_database


def test_export_replay_preserves_fills_and_rejects_ambiguous_replacements():
    engine = open_database()
    try:
        with engine.begin() as db:
            history = AccountHistory("investment", {}, {2025: (D(0), D(100))})
            seed_history(db, {"A": history}, "tracker", 2025)
            db.execute(text("INSERT INTO broker_account VALUES(1,'001')"))
            db.execute(text("UPDATE reporting_account SET broker_id=1"))
            buy = [
                "2025-01-07 12:00:00 AM",
                "2025-01-08",
                "Buy",
                "ABC",
                "Sample",
                "2",
                "20",
                "-40",
                "-1",
                "-41",
                "CAD",
                "001",
                "Trades",
                "Individual TFSA",
            ]
            source = ("original", [HEADERS, buy, buy])
            assert seed_activities(db, [source, source]) == 2
            assert seed_activities(db, [source]) == 2
            with pytest.raises(ValueError, match="overlapping"):
                seed_activities(db, [source, ("other", [HEADERS, buy])])
            with pytest.raises(ValueError, match="changed"):
                seed_activities(db, [("other", [HEADERS, buy])])
            buy[7] = "0"
            with pytest.raises(ValueError, match="row 2"):
                seed_activities(db, [("bad", [HEADERS, buy])])
            assert db.scalar(text("SELECT count(*) FROM export_activity")) == 2
    finally:
        engine.dispose()


def test_verified_history_replays_without_merging_payments_or_counting_insurance():
    day = date(2025, 1, 1)
    accounts = {
        "Investments": AccountHistory(
            "investment",
            {
                2: (date(2024, 1, 1), D(100)),
                3: (day, D("-30.0125")),
            },
            {2025: (D("110.0125"), D(88))},
        ),
        "Savings": AccountHistory(
            "savings", {2: (day, D("30.0125"))}, {2025: (D(0), D("33.01375"))}
        ),
        "Policy": AccountHistory(
            "insurance", {2: (day, D(100)), 3: (day, D(100))}, {2025: (D(0), D(180))}
        ),
    }
    engine = open_database()
    try:
        with engine.begin() as db:
            assert seed_history(db, accounts, "source", 2025)
        with engine.begin() as db:
            assert not seed_history(db, accounts, "source", 2025)
            saved = load_history(db)
        result = historical_result(saved, year=2025)
        assert result.contributions == 0 and result.gain == D("11.00125")
        assert result.rate == pytest.approx(0.1)
        assert historical_result(saved, year=2024) is None
        assert historical_result(saved).contributions == 100
        assert historical_result(saved, label="Policy", year=2025).contributions == 200
        with engine.begin() as db, pytest.raises(ValueError, match="changed"):
            seed_history(db, accounts, "modified", 2025)
    finally:
        engine.dispose()


def test_missing_or_inconsistent_history_rolls_back_all_accounts():
    engine = open_database()
    try:
        good = AccountHistory("investment", {}, {2025: (D(0), D(100))})
        bad = AccountHistory(
            "savings", {}, {2024: (D(0), D(100)), 2025: (D(101), D(110))}
        )
        with pytest.raises(ValueError, match="Opening balance"), engine.begin() as db:
            seed_history(db, {"A": good, "B": bad}, "source", 2025)
        with engine.connect() as db:
            assert not load_history(db)
            assert db.scalar(text("SELECT count(*) FROM performance_source")) == 0
    finally:
        engine.dispose()


def test_unexplained_opening_allows_annual_but_blocks_lifetime():
    history = {
        "A": AccountHistory(
            "investment",
            {1: (date(2025, 1, 1), D(10))},
            {2025: (D(100), D(121))},
        )
    }
    assert historical_result(history, year=2025).rate == pytest.approx(0.1)
    assert historical_result(history) is None
