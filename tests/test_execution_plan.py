"""Check report sequencing against the final per-account cash requirements."""

from datetime import date
from io import StringIO
from unittest.mock import patch

import pytest
from rich.console import Console

from src import display
from src.fx_conversions import calculate_currency_needs
from src.fx_rate import DlrQuotes
from src.models import (
    TradeRecommendation,
    TransferProgress,
    TransferRecommendation,
    TransientAlert,
)
from src.portfolio import AccountInfo, ExternalBalance, PortfolioSummary, Position
from src.redemption import RedemptionLimit
from src.report_builder import build_execution_plan

SAVINGS = "SAVEN:0001234"


def portfolio(cad=0, usd=0):
    return PortfolioSummary(
        accounts=[
            AccountInfo(
                "1111", "Margin", "Individual", "Alex", cash_cad=cad, cash_usd=usd
            ),
            AccountInfo("2222", "TFSA", "Individual", "Alex", cash_cad=1410),
        ],
        external_balances={SAVINGS: ExternalBalance(5000, "", "", "Saven", "HISA")},
        total_value_cad=10000,
    )


def order(symbol, action, amount, currency="CAD", account="1111"):
    return TradeRecommendation(
        symbol,
        action,
        10,
        account,
        "TFSA" if account == "2222" else "Margin",
        "Alex",
        amount / 10,
        currency,
        amount,
        note="Example",
    )


def transfer(action, amount, pending=False):
    return TransferRecommendation(
        SAVINGS, action, amount, "1111", "Margin", "Alex", in_progress=pending
    )


def conversions(p, actions):
    return calculate_currency_needs(
        actions, p.accounts, 1.4, DlrQuotes(14, 14, 10, 10, 1.4), {"VTI": 100}, 10
    )


def render(p, actions, *, alerts=(), reviews=(), width=140):
    out = StringIO()
    with patch.object(
        display, "console", Console(file=out, width=width, force_terminal=False)
    ):
        display.display_full_report(
            portfolio=p,
            current_allocations={"VTI": 90},
            targets={"VTI": 100},
            accuracy=90,
            trades=actions,
            currency_conversions=conversions(p, actions),
            transient_alerts=alerts,
            usd_to_cad_rate=1.4,
            redemption_reviews=reviews,
            projected_allocations={"VTI": 100} if actions else None,
        )
    return out.getvalue()


def assert_sequence(text, *parts):
    start = 0
    for part in parts:
        start = text.index(part, start) + len(part)


def test_before_and_after_in_different_accounts():
    p = portfolio()
    actions = [
        order("VTI", "BUY", 1000, "USD", "2222"),
        order("QQQ", "SELL", 1000, "USD"),
        transfer("DEPOSIT", 1390),
    ]
    text = render(p, actions)
    assert_sequence(
        text,
        "Before Trading",
        "CAD -> USD",
        "$1,410.00 CAD",
        "Recommended Trades",
        "After Trading",
        "USD -> CAD",
        "US$10.00",
        "$1,390.00 CAD",
        "Saven Transfers",
        "Projected Allocation",
    )
    assert text.count("Currency Conversions") == 2
    assert text.count("Recommended Trades") == 1
    assert text.count("Planned") == 1


@pytest.mark.parametrize("direction", ["CAD_TO_USD", "USD_TO_CAD"])
def test_sale_conversion_purchase_order(direction):
    p = portfolio()
    if direction == "CAD_TO_USD":
        # The existing CAD covers the DLR shares but the fee needs a sale.
        p.accounts[0].cash_cad = 1400
        actions = [order("VTI", "BUY", 1000, "USD"), order("ZAG", "SELL", 10)]
    else:
        actions = [order("VCN", "BUY", 1390), order("QQQ", "SELL", 1000, "USD")]
    text = render(p, actions)
    assert_sequence(
        text,
        "Recommended Trades",
        "SELL",
        "Currency Conversions",
        "BUY",
        "After FX",
        "Projected Allocation",
    )
    assert "Before Trading" not in text and "After Trading" not in text
    assert text.count("Recommended Trades") == 1
    assert actions[0].note == "Example"


def test_inbound_transfer_only_marks_buys_that_need_it():
    p = portfolio(cad=100)
    actions = [
        order("B", "BUY", 400),
        transfer("WITHDRAW", 400),
        order("A", "BUY", 100),
    ]
    text = render(p, actions)
    assert_sequence(
        text,
        "Before Trading",
        "Saven Transfers",
        "Recommended Trades",
        "After Saven transfer",
        "Projected Allocation",
    )
    assert text.count("After Saven transfer") == 1
    assert "After Trading" not in text
    assert [o.note for o in build_execution_plan(p, actions, []).orders] == [
        "Example",
        "Example\nAfter Saven transfer",
    ]


def test_conversion_for_both_purchase_and_deposit_is_only_shown_once():
    p = portfolio(usd=1000)
    actions = [order("VCN", "BUY", 390), transfer("DEPOSIT", 1000)]
    text = render(p, actions)
    assert_sequence(
        text,
        "Before Trading",
        "USD -> CAD",
        "Recommended Trades",
        "After FX",
        "After Trading",
        "Saven Transfers",
    )
    assert text.count("Currency Conversions") == 1


def test_sweep_with_no_purchase_shortfall_follows_trades():
    p = portfolio(cad=1410, usd=1000)
    p.accounts[0].positions.append(
        Position("VTI", 1, 1, 100, 100, "USD", "1111", "Margin", "Alex")
    )
    text = render(p, [order("VTI", "BUY", 1000, "USD")])
    assert_sequence(text, "Recommended Trades", "BUY", "After Trading", "CAD -> USD")
    assert "After FX" not in text and "Before Trading" not in text


def test_progress_and_redemption_are_separate_from_new_instructions():
    p = portfolio()
    acct = p.accounts[0]
    acct.positions.append(
        Position("FUND", 1, 60, 600, 10, "CAD", "1111", "Margin", "Alex")
    )
    alerts = [
        TransientAlert(
            "DLR.TO", 12, "1111", "Margin", "Alex", "Excluded from rebalancing"
        )
    ]
    reviews = [(acct, "FUND", RedemptionLimit(37, "", date(2027, 3, 15)), 12)]
    text = render(
        p,
        [transfer("WITHDRAW", 500, True), order("VCN", "BUY", 500)],
        alerts=alerts,
        reviews=reviews,
    )
    assert_sequence(
        text,
        "In Progress",
        "DLR.TO",
        "In transit",
        "Redemption Eligibility",
        "Redeem 12 mature units",
        "Recommended Trades",
        "After Saven transfer",
    )
    for absent in ("Before Trading", "After Trading", "Planned", "Confirm fee-free"):
        assert absent not in text


def test_unposted_and_new_transfers_are_each_reported_once():
    p = portfolio(cad=500)
    p.transfer_progress.append(
        TransferProgress(
            SAVINGS,
            "DEPOSIT",
            "1111",
            "Margin",
            "Alex",
            1000,
            1000,
            0,
            1000,
            unposted_broker_cad=600,
        )
    )
    text = render(p, [transfer("DEPOSIT", 1000, True), transfer("DEPOSIT", 500)])
    assert_sequence(
        text,
        "In Progress",
        "$400.00",
        "In transit",
        "$600.00",
        "Sent (awaiting activity)",
        "Funding and Transfers",
        "$500.00",
        "Planned",
        "No trades recommended",
    )
    assert text.count("Sent (awaiting activity)") == 1
    assert "Before Trading" not in text and "After Trading" not in text


def test_no_activities_or_trades_omits_all_optional_steps():
    text = render(portfolio(), [])
    assert "No trades recommended" in text
    for absent in (
        "In Progress",
        "Redemption Eligibility",
        "Before Trading",
        "After Trading",
        "Funding and Transfers",
        "Projected Allocation",
    ):
        assert absent not in text


def test_same_currency_sale_funds_savings_without_fx():
    text = render(portfolio(), [order("ZAG", "SELL", 1000), transfer("DEPOSIT", 1000)])
    assert_sequence(
        text,
        "Recommended Trades",
        "SELL",
        "After Trading",
        "Saven Transfers",
        "Projected Allocation",
    )
    assert "Before Trading" not in text and "Currency Conversions" not in text


def test_in_flight_receipt_funds_fx_and_an_independent_order_keeps_its_note():
    p = portfolio(cad=100)
    actions = [
        transfer("WITHDRAW", 1410, True),
        order("VTI", "BUY", 1000, "USD"),
        order("VCN", "BUY", 100, account="2222"),
    ]
    plan = build_execution_plan(p, actions, conversions(p, actions))
    assert plan.fx_waits == {"1111": "After Saven transfer"}
    assert plan.orders[-1].note == "Example"
    text = render(p, actions)
    assert_sequence(
        text,
        "In transit",
        "Before Trading",
        "After Saven transfer",
        "Recommended Trades",
        "After FX",
    )
    assert text.count("Saven Transfers") == 1 and "Planned" not in text


def test_savings_only_shortfall_converts_after_native_buy():
    p = portfolio(cad=390, usd=1000)
    actions = [order("VCN", "BUY", 390), transfer("DEPOSIT", 1390)]
    text = render(p, actions, width=80)
    assert_sequence(
        text,
        "Recommended Trades",
        "BUY",
        "After Trading",
        "USD -> CAD",
        "US$1,000.00",
        "$1,390.00",
        "Saven Transfers",
    )
    assert "After FX" not in text and "Before Trading" not in text


def test_transfer_and_conversion_without_orders_use_one_funding_section():
    text = render(portfolio(usd=1000), [transfer("DEPOSIT", 1390)])
    assert_sequence(
        text,
        "Funding and Transfers",
        "USD -> CAD",
        "Saven Transfers",
        "No trades recommended",
    )
    assert "Before Trading" not in text and "After Trading" not in text


def test_existing_debit_with_sale_and_no_buy_has_no_empty_buy_step():
    text = render(portfolio(cad=-1390), [order("QQQ", "SELL", 1000, "USD")])
    assert_sequence(text, "Recommended Trades", "SELL", "After Trading", "USD -> CAD")
    assert "No trades recommended" not in text
