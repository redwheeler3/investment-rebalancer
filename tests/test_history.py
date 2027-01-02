"""Daily valuations, intraday highs and year-to-date reporting."""

import json
from datetime import UTC, date, datetime
from unittest.mock import patch

import pytest

from src.history import (
    AllTimeHigh,
    HistoryPoint,
    get_all_time_high,
    get_year_to_date_history,
    household_date,
    record_value,
)


@pytest.fixture
def history_file(tmp_path):
    """Provide a plaintext test double for the encrypted history store."""
    hf = tmp_path / "data" / "portfolio_history.jsonl"

    def read_text(path):
        return path.read_text(encoding="utf-8")

    def write_text(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")

    with (
        patch("src.history.get_history_file", return_value=hf),
        patch("src.history.read_encrypted_text", side_effect=read_text),
        patch("src.history.write_encrypted_text", side_effect=write_text),
    ):
        yield hf


def seed(history_file, *observations):
    history_file.parent.mkdir(parents=True)
    history_file.write_text(
        "".join(
            json.dumps({"date": day, "value": value, "high": high}) + "\n"
            for day, value, high in observations
        ),
        encoding="utf-8",
    )


def test_one_record_per_day_preserves_latest_and_peak(history_file):
    first, second = date(2026, 12, 30), date(2026, 12, 31)
    record_value(100, as_of=first)
    record_value(110, as_of=first)
    record_value(120, as_of=second)
    record_value(105, as_of=second)
    assert [json.loads(line) for line in history_file.read_text().splitlines()] == [
        {"date": first.isoformat(), "value": 110, "high": 110},
        {"date": second.isoformat(), "value": 105, "high": 120},
    ]


def test_first_observation_uses_live_value(history_file):
    today = household_date()
    assert get_all_time_high(500) == AllTimeHigh(500, today.isoformat(), True, 0)
    assert get_year_to_date_history(500) == [HistoryPoint(today, 500, 500)]


@pytest.mark.parametrize(
    "current,expected",
    [
        (110, AllTimeHigh(110, "2027-01-02", True, 0)),
        (100, AllTimeHigh(100, "2027-01-02", True, 0)),
        (90, AllTimeHigh(100, "2026-12-31", False, -10)),
    ],
)
def test_peak_and_drawdown_use_intraday_high(history_file, current, expected):
    seed(history_file, ("2026-12-31", 85, 100))
    assert get_all_time_high(current, as_of=date(2027, 1, 2)) == expected


@pytest.mark.parametrize("prior_high", [490, 520])
def test_ytd_includes_only_elapsed_days_and_uses_live_close(history_file, prior_high):
    seed(
        history_file,
        ("2026-12-31", 400, 400),
        ("2027-01-01", 450, 450),
        ("2027-01-04", 490, prior_high),
        ("2027-02-01", 600, 600),
    )
    today = date(2027, 1, 4)
    assert get_year_to_date_history(510, as_of=today) == [
        HistoryPoint(date(2027, 1, 1), 450, 450),
        HistoryPoint(today, 510, max(prior_high, 510)),
    ]


def test_household_new_year_boundary():
    local = datetime.fromisoformat("2026-12-31T19:30:00-08:00")
    assert (
        household_date(local.astimezone(UTC))
        == household_date(local)
        == date(2026, 12, 31)
    )
