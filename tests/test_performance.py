"""Return calculations use true cash-flow dates and a 365-day XIRR year."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from src.dashboard.performance import (
    money_weighted_return,
    performance,
    time_weighted_return,
)

START = date(2024, 1, 1)


def test_period_return_starts_when_funded_and_keeps_decimal_flows():
    mid = START + timedelta(days=180)
    end = mid + timedelta(days=120)
    flows = [
        (START - timedelta(days=1), D(999)),
        (mid, D("50.0025")),
        (mid, D("49.9975")),
        (end + timedelta(days=1), D(-999)),
    ]
    result = performance(START, end, D(0), D(110), flows)
    assert result.contributions == 100
    assert result.gain == 10
    assert result.rate == pytest.approx(0.10)
    assert performance(
        START, end, D(0), D(110), flows, annualized=True
    ).rate == pytest.approx(1.1 ** (365 / 120) - 1)


def test_deposit_before_loss_changes_investor_return():
    end = START + timedelta(days=364)
    mid = START + timedelta(days=182)
    flows = [(mid, D(120000))]
    result = performance(START, end, D(100000), D(216000), flows)
    assert result.gain == -4000
    assert result.rate == pytest.approx(-0.025, abs=0.0001)
    assert time_weighted_return(
        result.opening, result.closing, flows, {mid: D(120000)}
    ) == pytest.approx(0.08)
    assert time_weighted_return(result.opening, result.closing, flows, {}) is None


@pytest.mark.parametrize(
    "amounts,expected",
    [
        ([100, -230, 132], None),  # Both 10% and 20% annualized satisfy this sequence.
        (
            [100, -220, 121],
            0.10,
        ),  # A repeated root, with no sign change at the solution.
        ([100, -40, -20], -0.3101020514433644),
        ([100, -10, 20], None),
        ([100, -100], 0.0),
        ([100], None),
    ],
)
def test_unique_solution_required(amounts, expected):
    flows = [(START + timedelta(days=365 * i), D(v)) for i, v in enumerate(amounts)]
    rate = money_weighted_return(flows, annualized=True)
    if expected is None:
        assert rate is None
    else:
        assert rate == pytest.approx(expected)
