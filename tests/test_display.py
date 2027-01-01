"""Tests for terminal display helpers."""

from datetime import UTC, date, datetime
from io import StringIO

import pytest
from rich.console import Console

from src import display
from src.history import AllTimeHigh, HistoryPoint
from src.portfolio import PortfolioSummary


@pytest.mark.parametrize("width", [80, 121])
def test_report_centers_headings_summary_and_empty_trade_message(monkeypatch, width):
    output = StringIO()
    monkeypatch.setattr(display, "console", Console(file=output, width=width))
    display.display_full_report(
        portfolio=PortfolioSummary([], total_value_cad=9900, cash_cad_total=9900),
        current_allocations={"CAD": 100},
        targets={"CAD": 100},
        accuracy=100,
        trades=[],
        currency_conversions=[],
        transient_alerts=[],
        usd_to_cad_rate=1.4,
        all_time_high=AllTimeHigh(10000, "2026-04-21", False, -1),
    )
    lines = output.getvalue().splitlines()

    def line_with(label):
        return next(line for line in lines if label in line)

    def centered(line):
        left = len(line) - len(line.lstrip())
        right = width - len(line.rstrip())
        assert abs(left - right) <= 1, line

    centered(line_with("PORTFOLIO REBALANCER"))
    for title in (
        "Portfolio Holdings",
        "Account Summary",
        "Current vs Target Allocation",
        "Recommended Trades",
        "No trades recommended.",
    ):
        line = line_with(title)
        assert line.strip() == title
        centered(line)

    # The longest row sets the block width. All values share one column.
    peak = line_with("All-Time High:")
    centered(peak)
    value_column = peak.index("$10,000.00")
    assert line_with("Portfolio Value:").index("$9,900.00") == value_column
    assert line_with("Accuracy Score:").index("100.0%") == value_column


def test_ytd_chart_high_uses_intraday_high(monkeypatch):
    """Chart footer High should use daily high, not latest daily value."""
    output = StringIO()
    monkeypatch.setattr(
        display,
        "console",
        Console(file=output, width=120, height=30, force_terminal=False),
    )

    today = datetime.now(UTC).astimezone().date()
    history_points = [
        HistoryPoint(date=date(today.year, 1, 1), value=100.0, high=100.0),
        HistoryPoint(date=today, value=90.0, high=120.0),
    ]

    display.display_year_to_date_chart(history_points, console_height=14)

    rendered = output.getvalue()
    assert "Latest $90.00" in rendered
    assert "High $120.00" in rendered


@pytest.mark.parametrize("width", [60, 80, 121, 144])
def test_ytd_chart_centers_panel_without_shifting_rows(monkeypatch, width):
    output = StringIO()
    monkeypatch.setattr(display, "console", Console(file=output, width=width))
    # The intraday high leaves empty rows above the highest closing value.
    points = [
        HistoryPoint(date(2026, 1, 1), 3100000, 3100000),
        HistoryPoint(date(2026, 12, 31), 3400000, 3700000),
    ]
    display.display_year_to_date_chart(points, console_height=23)

    lines = output.getvalue().splitlines()
    axis = next(line for line in lines if "+-" in line)
    column = axis.index("+")
    assert {line.index("|") for line in lines if "|" in line} == {column}
    dates = next(line for line in lines if "Jan 01" in line)
    assert dates.index("Jan 01") == column + 1
    # An interior tick should sit over the space in "Apr 01", for example.
    tick = axis.index("+", column + 1)
    assert dates[tick : tick + 3] == " 01"
    left = len(axis) - len(axis.lstrip())
    right = width - len(axis.rstrip())
    assert abs(left - right) <= 1


@pytest.mark.parametrize("day", [1, 5, 6])
def test_ytd_chart_fits_first_date_label_in_a_short_series(monkeypatch, day):
    output = StringIO()
    monkeypatch.setattr(display, "console", Console(file=output, width=100))
    display.display_year_to_date_chart(
        [HistoryPoint(date(2027, 1, day), 100, 100)], console_height=14
    )
    assert "Jan 01" in output.getvalue()
    assert "Latest $100.00" in output.getvalue()


def test_household_value_shows_day_change_without_label(monkeypatch):
    output = StringIO()
    monkeypatch.setattr(
        display, "console", Console(file=output, width=140, force_terminal=False)
    )
    display.display_daily_change(10100, 100, 10)
    rendered = output.getvalue()
    assert "Priced holdings:" not in rendered
    assert "$10,100.00" in rendered and "+$100.00 (+10.0%)" in rendered


def test_allocation_tables_hide_internal_transit_key(monkeypatch):
    output = StringIO()
    monkeypatch.setattr(display, "console", Console(file=output, width=100))
    allocations = {"ETF": 90, "TRANSIT:SAVEN:1006": 10}
    display.display_allocations(allocations, {"ETF": 100}, 0.1)
    display.display_projected_allocations(allocations, {"ETF": 100}, 0.1)
    assert "Transit" not in output.getvalue() and "TRANSIT" not in output.getvalue()
    assert output.getvalue().count("ETF") == 2
