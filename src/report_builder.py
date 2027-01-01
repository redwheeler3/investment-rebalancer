"""Report assembly — pure calculation.

Builds the high-level report data structure from an already-priced portfolio.
No side effects: history recording is handled by the caller (main.py).
"""

from dataclasses import dataclass, field, replace
from datetime import date

from src.fx_conversions import CurrencyConversion
from src.fx_math import build_account_trade_impacts, net_account_cash
from src.history import (
    AllTimeHigh,
    HistoryPoint,
    get_all_time_high,
    get_year_to_date_history,
)
from src.models import TradeRecommendation, TransferRecommendation, TransientAlert
from src.portfolio import (
    AllocationSnapshot,
    build_allocation_snapshot,
    simulate_rebalance,
)
from src.tactical import TacticalPosture


@dataclass
class ExecutionPlan:
    """Report order for the final netted actions. Each action appears once."""

    in_progress: list[TransferRecommendation] = field(default_factory=list)
    withdrawals: list[TransferRecommendation] = field(default_factory=list)
    deposits: list[TransferRecommendation] = field(default_factory=list)
    orders: list[TradeRecommendation] = field(default_factory=list)
    before_fx: list[CurrencyConversion] = field(default_factory=list)
    between_fx: list[CurrencyConversion] = field(default_factory=list)
    after_fx: list[CurrencyConversion] = field(default_factory=list)
    fx_waits: dict[str, str] = field(default_factory=dict)


def build_execution_plan(portfolio, trades, conversions) -> ExecutionPlan:
    """Sequence existing instructions without changing sizing or projected balances."""
    plan = ExecutionPlan()
    receipts = []
    arrivals = {}
    providers = {}
    for action in trades:
        if not isinstance(action, TransferRecommendation):
            plan.orders.append(action)
            continue
        if action.in_progress:
            plan.in_progress.append(action)
        elif action.action == "WITHDRAW":
            plan.withdrawals.append(action)
        else:
            plan.deposits.append(action)
        if action.action == "WITHDRAW":
            # One savings provider per linked brokerage account. An in-flight
            # receipt can fund a future order without becoming a new request.
            number = action.account_number
            receipts.append(action)
            arrivals[number] = arrivals.get(number, 0) + action.amount_cad
            providers[number] = portfolio.external_balances[action.symbol].display_name

    # Exclude savings deposits here. A shortfall caused only by an outbound
    # transfer or a sweep does not block the preceding purchases.
    impacts = build_account_trade_impacts(plan.orders + receipts)
    sales = build_account_trade_impacts([t for t in plan.orders if t.action == "SELL"])
    buys = {(t.account_number, t.currency) for t in plan.orders if t.action == "BUY"}
    accounts = {a.number: a for a in portfolio.accounts}
    funds = {n: net_account_cash(a, sales.get(n)) for n, a in accounts.items()}
    fx_currency = {}
    for conversion in conversions:
        n = conversion.account_number
        account = accounts[n]
        net = net_account_cash(account, impacts.get(n))
        to_usd = conversion.direction == "CAD_TO_USD"
        destination = "USD" if to_usd else "CAD"
        shortfall = -(net.usd if to_usd else net.cad)
        source = account.cash_cad if to_usd else account.cash_usd
        cost = conversion.source_amount + (conversion.fee if to_usd else 0)
        receipt = arrivals.get(n, 0) if to_usd else 0
        if shortfall <= 0.005 or (n, destination) not in buys:
            plan.after_fx.append(conversion)
            # A sweep uses what remains after native purchases and sales.
            if receipt and cost > net.cad - receipt + 0.005:
                plan.fx_waits[n] = f"After {providers[n]} transfer"
            continue

        # The final net conversion can cover multiple purchases and a sweep.
        # Place the whole instruction at the first stage that can pay for it.
        if cost > source + receipt + 0.005:
            plan.between_fx.append(conversion)
        else:
            plan.before_fx.append(conversion)
        fx_currency[n] = destination
        from_transfer = min(receipt, max(0, cost - source))
        if from_transfer > 0.005:
            plan.fx_waits[n] = f"After {providers[n]} transfer"
            arrivals[n] -= from_transfer
        funds[n].add("CAD" if to_usd else "USD", -(cost - from_transfer))

    # Spend native cash in displayed order. A later buy may need a transfer
    # or FX even though the first buy in the same account is fully funded.
    plan.orders.sort(key=trade_order_key)
    for index, order in enumerate(plan.orders):
        if order.action != "BUY":
            continue
        n = order.account_number
        cash = funds[n]
        cad = order.currency == "CAD"
        available = cash.cad if cad else cash.usd
        cash.add(order.currency, -order.estimated_value)
        # Compare the shortfall before and after this order. Only label
        # the part of a transfer actually consumed by this specific buy.
        short = order.estimated_value - available
        if short <= 0.005:
            continue
        receipt = arrivals.get(n, 0) if cad else 0
        waits = []
        if receipt > max(0, -available) + 0.005:
            waits.append(f"{providers[n]} transfer")
        if fx_currency.get(n) == order.currency and short > receipt + 0.005:
            waits.append("FX")
        if waits:
            # Keep the trade rationale, with one explicit funding cue in place
            # of the planner's provisional FX marker.
            reason = order.note.removesuffix(" (FX)")
            timing = "After " + " and ".join(waits)
            plan.orders[index] = replace(
                order, note=f"{reason}\n{timing}" if reason else timing
            )
    return plan


def trade_order_key(trade: TradeRecommendation) -> tuple:
    """Present sales first, then native-funded buys before cross-currency buys."""
    return (
        trade.owner,
        trade.account_type,
        trade.account_number,
        trade.action == "BUY",
        trade.requires_fx,
        trade.symbol,
    )


@dataclass
class RebalanceReportData:
    """All calculated data needed to render the rebalancing report."""

    current: AllocationSnapshot
    transient_alerts: list[TransientAlert]
    trades: list[TradeRecommendation | TransferRecommendation]
    currency_conversions: list[CurrencyConversion]
    projected: AllocationSnapshot | None = None
    all_time_high: AllTimeHigh = None
    ytd_history: list[HistoryPoint] = field(default_factory=list)
    tactical_posture: TacticalPosture | None = None


def build_report_data(
    portfolio,
    targets: dict,
    usd_to_cad_rate: float,
    trades: list[TradeRecommendation | TransferRecommendation],
    currency_conversions: list[CurrencyConversion],
    transient_alerts: list[TransientAlert],
    hidden_symbols: set[str],
    tactical_posture: TacticalPosture | None = None,
    *,
    as_of: date | None = None,
) -> RebalanceReportData:
    """Calculate all report inputs from the current portfolio state."""
    current_snapshot = build_allocation_snapshot(
        portfolio,
        targets,
        usd_to_cad_rate,
        excluded_symbols=hidden_symbols,
    )

    projected_snapshot = None
    if trades or currency_conversions:
        projected_snapshot = simulate_rebalance(
            portfolio,
            trades,
            targets,
            usd_to_cad_rate,
            hidden_symbols=hidden_symbols,
            conversions=currency_conversions,
        )

    all_time_high = get_all_time_high(
        current_value=portfolio.total_value_cad, as_of=as_of
    )
    ytd_history = get_year_to_date_history(
        current_value=portfolio.total_value_cad, as_of=as_of
    )

    return RebalanceReportData(
        current=current_snapshot,
        transient_alerts=transient_alerts,
        trades=trades,
        currency_conversions=currency_conversions,
        projected=projected_snapshot,
        all_time_high=all_time_high,
        ytd_history=ytd_history,
        tactical_posture=tactical_posture,
    )
