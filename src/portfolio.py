"""
Portfolio data model and allocation math.

Collects positions and balances from all accounts across all Questrade logins,
builds a unified portfolio view, calculates allocation percentages and drift,
and projects what the portfolio would look like after a set of trades.
"""

import logging
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import requests

from src.encrypted_state import read_encrypted_json, write_encrypted_json
from src.fx_math import (
    build_account_trade_impacts,
    cad_to_usd_conversion_for_target,
    net_account_cash,
    to_cad,
    usd_to_cad_conversion_for_target,
)
from src.models import TransferProgress
from src.paths import get_data_dir
from src.questrade_client import RETRYABLE_HTTP_STATUSES
from src.redemption import RedemptionLimit, RedemptionRule, account_redemption_limits


def is_gic_group(symbol: str) -> bool:
    return re.fullmatch(r"GIC:[1-9][0-9]*Y", symbol) is not None


def _quote_divisor(quantity, price, market_value):
    """Verify the broker's quote basis against the position's native market value."""
    if market_value > 0:
        for divisor in (1, 100):
            if math.isclose(quantity * price / divisor, market_value, rel_tol=0.0001):
                return divisor
    return None


def _locked_bond_target(symbol, details, currency, quote_divisor):
    """Only the verified compound-certificate format identifies an original term."""
    description = str(details.get("description", "")).strip()
    if details.get("securityType") != "Bond" or details.get("isTradable") is True:
        if details.get("securityType") == "Bond" and (
            quote_divisor is None or re.search(r"\bGIC\b", description, re.IGNORECASE)
        ):
            return symbol
        # Missing metadata must not turn a percent-of-par quote into share proceeds.
        if quote_divisor == 100:
            return symbol
        return None
    if (
        currency == "CAD"
        and details.get("isQuotable") is False
        and details.get("isTradable") is False
    ):
        match = re.fullmatch(
            r".+?\s+MAT\s+(\d{2}/\d{2}/\d{4})\s+\d+(?:\.\d+)?%\s+([1-9]\d*)Y\s+CPD",
            description,
            re.IGNORECASE,
        )
        if match:
            try:
                month, day, year = map(int, match[1].split("/"))
                date(year, month, day)
            except ValueError:
                pass
            else:
                return f"GIC:{match[2]}Y"
    return symbol  # Keep the broker value visible under its own name pending review.


def _coerce_numeric(value, default: float = 0.0) -> float:
    """Convert an API field to float, defaulting to 0.0 for None."""
    return float(value) if value is not None else default


def _required_amount(row, key):
    value = row.get(key)
    if isinstance(value, bool) or value is None or not math.isfinite(float(value)):
        raise ValueError(f"Missing or invalid broker amount: {key}.")
    return float(value)


def _normalize_currency(value) -> str | None:
    """Normalize API currency values to CAD/USD when possible."""
    if not value:
        return None

    normalized = str(value).strip().upper()
    return normalized if normalized in {"CAD", "USD"} else None


def _resolve_position_currency(
    pos: dict, symbol_id: int, symbol: str, details: dict
) -> str:
    """Require Questrade-provided currency data for each position."""
    currency = _normalize_currency(pos.get("currency")) or _normalize_currency(
        details.get("currency")
    )
    if currency:
        return currency

    raise RuntimeError(
        f"Could not determine currency for symbol '{symbol}' (symbolId={symbol_id}) from Questrade data. "
        "Stopping rather than guessing from the symbol name."
    )


@dataclass
class Position:
    """A single position in a specific account."""

    symbol: str
    symbol_id: int
    quantity: float
    market_value: float  # In the position's native currency
    current_price: float
    currency: str  # "CAD" or "USD"
    account_number: str
    account_type: str
    owner: str  # Friendly owner/display label from config
    average_cost: float = 0.0


@dataclass
class AccountInfo:
    """Information about a single Questrade account."""

    number: str
    account_type: str  # e.g., "Margin", "TFSA", "RRSP"
    client_account_type: str  # e.g., "Individual", "Corporation" (from Questrade API)
    owner: str  # Display owner label shown in reports
    positions: list["Position"] = field(default_factory=list)
    cash_cad: float = 0.0
    cash_usd: float = 0.0
    redemption_limits: dict[str, RedemptionLimit] = field(default_factory=dict)
    start_of_day_cash_cad: float | None = None
    cash_observed_at: datetime | None = None


@dataclass
class HoldingAccountDetail:
    """How a holding is distributed within a specific account."""

    account_number: str
    account_type: str
    owner: str
    quantity: float
    market_value: float


@dataclass
class HoldingSummary:
    """Aggregated holding data across all accounts for one symbol."""

    value_cad: float = 0.0
    total_quantity: float = 0.0
    current_price: float = 0.0
    currency: str = "CAD"
    bid_price: float = 0.0
    ask_price: float = 0.0
    prev_close_price: float = 0.0
    accounts: list["HoldingAccountDetail"] = field(default_factory=list)
    locked_bond_target: str | None = None
    quote_divisor: int | None = (
        1  # Raw quote units per holding unit; None if unverified.
    )
    last_trade_day: str | None = None


@dataclass
class ExternalBalance:
    """A dated external account balance, unavailable for brokerage trades."""

    balance_cad: float
    last_transaction_date: str
    source_modified_at: str
    display_name: str
    account_type: str


@dataclass
class PortfolioSummary:
    """Aggregated portfolio across all accounts."""

    accounts: list["AccountInfo"]
    holdings: dict[str, "HoldingSummary"] = field(default_factory=dict)
    total_value_cad: float = 0.0
    cash_cad_total: float = 0.0
    cash_usd_total: float = 0.0
    external_balances: dict[str, ExternalBalance] = field(default_factory=dict)
    transfer_progress: list[TransferProgress] = field(default_factory=list)


@dataclass
class AllocationSnapshot:
    """A complete allocation view with derived drift and accuracy metrics."""

    allocations: dict
    drifts: dict
    accuracy: float
    total_value_cad: float


def build_portfolio(
    clients: list, usd_to_cad_rate: float, redemption_rules=None
) -> PortfolioSummary:
    """
    Build a unified portfolio from multiple Questrade client connections.

    All positions are included in the canonical holdings map. Callers that
    need a filtered view (for example, excluding transient symbols from
    rebalancing) should derive that view explicitly with get_holdings_view().

    Args:
        clients: List of QuestradeClient instances.
        usd_to_cad_rate: Current USD/CAD exchange rate.

    Returns:
        PortfolioSummary with all accounts, positions, and aggregated values.
    """
    all_accounts = []
    holdings = {}  # symbol -> HoldingSummary
    total_value_cad = 0.0
    total_cash_cad = 0.0
    total_cash_usd = 0.0

    lot_path = None
    saved_lots = {}
    if redemption_rules and any(
        rule.minimum_months for rule in redemption_rules.values()
    ):
        lot_path = get_data_dir() / "redemption_lots.json"
        if lot_path.exists():
            saved_lots = read_encrypted_json(lot_path)
    updated_lots = dict(saved_lots)

    account_numbers = set()
    security_ids = {}
    for client in clients:
        accounts = client.get_accounts()

        raw_positions_by_account = {}
        symbol_ids = set()
        for acct in accounts:
            acct_number = acct["number"]
            if acct_number in account_numbers:
                raise ValueError("A brokerage account appears more than once.")
            account_numbers.add(acct_number)
            raw_positions = client.get_positions(acct_number)
            raw_positions_by_account[acct_number] = raw_positions
            for pos in raw_positions:
                symbol_id = int(_coerce_numeric(pos.get("symbolId", 0), default=0.0))
                if symbol_id > 0:
                    symbol_ids.add(symbol_id)

        symbol_details = {}
        if symbol_ids:
            for symbol_data in client.get_symbols(sorted(symbol_ids)):
                symbol_id = int(
                    _coerce_numeric(symbol_data.get("symbolId", 0), default=0.0)
                )
                if symbol_id > 0:
                    symbol_details[symbol_id] = symbol_data

        for acct in accounts:
            acct_number = acct["number"]
            acct_type = acct["type"]
            client_acct_type = acct.get("clientAccountType", "Individual")

            # Determine display owner name. Account-type-specific labels can be
            # overridden in private config, e.g. mapping "Corporation" to a
            # holding-company display name.
            display_owner = client.account_type_display_overrides.get(
                client_acct_type,
                client.owner_name,
            )

            # Get balances
            balances_data = client.get_balances(acct_number)
            cash_observed_at = datetime.now(UTC)
            balances = balances_data["perCurrencyBalances"]
            if not isinstance(balances, list) or not balances:
                raise ValueError("Missing per-currency balances.")
            cash = {}
            for bal in balances:
                currency = bal["currency"]
                amount = _required_amount(bal, "cash")
                if currency in cash or (currency not in {"CAD", "USD"} and amount):
                    raise ValueError("Duplicate or unsupported broker cash currency.")
                cash[currency] = amount
            cash_cad, cash_usd = cash.get("CAD", 0.0), cash.get("USD", 0.0)
            opening_cad = next(
                (
                    _required_amount(row, "cash")
                    for row in balances_data.get("sodPerCurrencyBalances", [])
                    if row["currency"] == "CAD"
                ),
                None,
            )

            # Get positions
            raw_positions = raw_positions_by_account.get(acct_number, [])
            positions = []

            for pos in raw_positions:
                symbol = pos.get("symbol") or ""
                quantity = _required_amount(pos, "openQuantity")
                if quantity < 0:
                    raise ValueError(
                        "Short positions are unsupported. Rebalancing requires long-only accounts."
                    )
                if quantity == 0 and pos.get("currentMarketValue") in (0, None):
                    continue
                market_value = _required_amount(pos, "currentMarketValue")
                current_price = _required_amount(pos, "currentPrice")
                if not symbol:
                    raise ValueError("Missing symbol for a broker position.")
                symbol_id = int(_coerce_numeric(pos.get("symbolId", 0), default=0.0))
                avg_cost = _coerce_numeric(pos.get("averageEntryPrice", 0.0))

                details = symbol_details.get(symbol_id, {})
                currency = _resolve_position_currency(pos, symbol_id, symbol, details)
                divisor = _quote_divisor(quantity, current_price, market_value)
                locked_target = _locked_bond_target(symbol, details, currency, divisor)
                rule = (redemption_rules or {}).get(symbol)
                if (
                    locked_target == symbol
                    and rule
                    and rule.minimum_months
                    and not re.search(
                        r"\bGIC\b", str(details.get("description", "")), re.IGNORECASE
                    )
                    and math.isclose(
                        quantity * current_price, market_value, abs_tol=0.01
                    )
                ):
                    # Explicit manual-redemption products have verified per-unit pricing.
                    locked_target = None

                if symbol in {"CAD", "USD"} or symbol.startswith(("TRANSIT:", "GIC:")):
                    raise ValueError(
                        f"Broker ticker {symbol} conflicts with a reserved portfolio key."
                    )
                if symbol in holdings and holdings[symbol].currency != currency:
                    raise ValueError(f"Conflicting broker currencies for {symbol}.")
                if (
                    symbol in holdings
                    and holdings[symbol].locked_bond_target != locked_target
                ):
                    raise ValueError(f"Conflicting broker bond details for {symbol}.")
                if (
                    symbol_id
                    and security_ids.setdefault(symbol, symbol_id) != symbol_id
                ):
                    raise ValueError(f"Conflicting broker security IDs for {symbol}.")

                if not locked_target:
                    divisor = 1
                if divisor is None:
                    current_price = market_value / quantity if quantity else 0.0
                    avg_cost = (
                        _coerce_numeric(pos.get("totalCost")) / quantity
                        if quantity
                        else 0.0
                    )
                else:
                    current_price /= divisor
                    avg_cost /= divisor
                position = Position(
                    symbol=symbol,
                    symbol_id=symbol_id,
                    quantity=quantity,
                    market_value=market_value,
                    current_price=current_price,
                    currency=currency,
                    account_number=acct_number,
                    account_type=acct_type,
                    owner=display_owner,
                    average_cost=avg_cost,
                )
                positions.append(position)

                # Convert to CAD for aggregation
                value_cad = market_value
                if currency == "USD":
                    value_cad = market_value * usd_to_cad_rate

                if symbol not in holdings:
                    if locked_target == symbol:
                        logging.getLogger(__name__).warning(
                            "Review %s: unrecognized bond details. Position excluded from trading.",
                            symbol,
                        )
                    holdings[symbol] = HoldingSummary(
                        locked_bond_target=locked_target,
                        quote_divisor=divisor,
                        current_price=current_price,
                        currency=currency,
                        bid_price=current_price,
                        ask_price=current_price,
                    )

                holding = holdings[symbol]
                if holding.quote_divisor != divisor:
                    holding.quote_divisor = None
                holding.value_cad += value_cad
                holding.total_quantity += quantity
                holding.current_price = current_price
                if holding.quote_divisor is None and holding.total_quantity:
                    native_value = (
                        holding.value_cad / usd_to_cad_rate
                        if currency == "USD"
                        else holding.value_cad
                    )
                    holding.current_price = native_value / holding.total_quantity
                holding.bid_price = holding.current_price
                holding.ask_price = holding.current_price
                holding.accounts.append(
                    HoldingAccountDetail(
                        account_number=acct_number,
                        account_type=acct_type,
                        owner=display_owner,
                        quantity=quantity,
                        market_value=market_value,
                    )
                )

            rules = dict(redemption_rules or {})
            for position in positions:
                if holdings[position.symbol].locked_bond_target:
                    rules[position.symbol] = RedemptionRule(None)
            account_info = AccountInfo(
                number=acct_number,
                account_type=acct_type,
                client_account_type=client_acct_type,
                owner=display_owner,
                positions=positions,
                redemption_limits=account_redemption_limits(
                    client, positions, rules, cache=updated_lots
                ),
                cash_cad=cash_cad,
                cash_usd=cash_usd,
                start_of_day_cash_cad=opening_cad,
                cash_observed_at=cash_observed_at,
            )
            all_accounts.append(account_info)

            # Add cash to total (convert USD cash to CAD)
            total_cash_cad += cash_cad
            total_cash_usd += cash_usd

    if lot_path and updated_lots != saved_lots:
        write_encrypted_json(lot_path, updated_lots)

    # Calculate total portfolio value in CAD
    total_value_cad = total_cash_cad + (total_cash_usd * usd_to_cad_rate)
    for holding in holdings.values():
        total_value_cad += holding.value_cad

    return PortfolioSummary(
        accounts=all_accounts,
        holdings=holdings,
        total_value_cad=total_value_cad,
        cash_cad_total=total_cash_cad,
        cash_usd_total=total_cash_usd,
    )


def get_position_value_cad(position: Position, usd_to_cad_rate: float) -> float:
    """Return a position's market value converted to CAD."""
    return (
        position.market_value * usd_to_cad_rate
        if position.currency == "USD"
        else position.market_value
    )


def get_account_positions_value_cad(
    account: AccountInfo, usd_to_cad_rate: float
) -> float:
    """Return the total CAD value of all non-zero positions in an account."""
    return sum(
        get_position_value_cad(pos, usd_to_cad_rate)
        for pos in account.positions
        if pos.quantity > 0
    )


def get_account_total_value_cad(account: AccountInfo, usd_to_cad_rate: float) -> float:
    """Return the full CAD value of an account including cash and positions."""
    return (
        account.cash_cad
        + (account.cash_usd * usd_to_cad_rate)
        + get_account_positions_value_cad(account, usd_to_cad_rate)
    )


def get_holdings_view(portfolio: PortfolioSummary, excluded_symbols: set) -> dict:
    """Return a holdings view, excluding specific symbols.

    The portfolio keeps one canonical holdings map. Callers that need a
    filtered view for rebalancing or allocation tables should request it
    explicitly instead of mutating portfolio state.
    """
    return {
        symbol: data
        for symbol, data in portfolio.holdings.items()
        if symbol not in excluded_symbols
    }


def calculate_allocations_for_values(
    holdings_value_cad: dict,
    total_value_cad: float,
    cash_cad_total: float,
    cash_usd_total: float,
    usd_to_cad_rate: float,
    excluded_symbols: set | None = None,
) -> dict:
    """Build allocation percentages from already-computed holding values."""
    if total_value_cad == 0:
        return {}

    allocations = {
        "CAD": (cash_cad_total / total_value_cad) * 100,
        "USD": ((cash_usd_total * usd_to_cad_rate) / total_value_cad) * 100,
    }

    for symbol, value_cad in holdings_value_cad.items():
        if excluded_symbols and symbol in excluded_symbols:
            continue
        allocations[symbol] = (value_cad / total_value_cad) * 100

    return allocations


def day_values(price, previous, quantity, currency, usd_to_cad):
    """CAD change and previous market value for the same units and FX rate."""
    return (
        to_cad((price - previous) * quantity, currency, usd_to_cad),
        to_cad(previous * quantity, currency, usd_to_cad),
    )


def _get_quote_trade_date(quote: dict):
    """Return the calendar date of the quote's last trade, if available."""
    last_trade_time = quote.get("lastTradeTime")
    if not last_trade_time:
        return None

    try:
        return datetime.fromisoformat(str(last_trade_time)).date()
    except ValueError:
        return None


def _get_prev_close_price(client, symbol_id: int, exclude_date=None) -> float:
    """Fetch the previous trading day's closing price for a symbol.

    Requests 10 calendar days of daily candles and returns the latest close
    strictly before exclude_date. Callers should pass the quote's last trade
    date so weekend/holiday runs compare the latest trade against the trading
    day before it, not against the computer's calendar date.

    Falls back to today's date when exclude_date is unavailable.
    Returns 0.0 if insufficient data is available.
    """
    reference_date = exclude_date or datetime.now(UTC).astimezone().date()
    start = reference_date - timedelta(days=10)

    start_time = f"{start.isoformat()}T00:00:00-05:00"
    end_time = f"{reference_date.isoformat()}T23:59:59-05:00"

    candles = client.get_candles(symbol_id, start_time, end_time, interval="OneDay")
    if not candles:
        return 0.0

    # Filter out the quote's own trade date. On non-trading days, the latest
    # quote is still from the previous trading session, so using date.today()
    # would incorrectly treat that session's close as the prior close.
    reference_date_str = reference_date.isoformat()
    prior_candles = [c for c in candles if c.get("start", "")[:10] < reference_date_str]

    if not prior_candles:
        return 0.0

    # The last prior candle is the most recent completed trading day
    return float(prior_candles[-1].get("close") or 0)


def fetch_quotes_for_holdings(portfolio: PortfolioSummary, clients: list):
    """
    Fetch bid/ask quotes and previous close prices for all holdings.

    Uses the first available client to fetch quotes and daily candles.
    Updates holdings with bid_price (for sells), ask_price (for buys),
    and prev_close_price (for day change calculations).

    Args:
        portfolio: The portfolio to update.
        clients: List of QuestradeClient instances.
    """
    if not clients:
        return

    # Collect all unique symbol IDs from positions
    symbol_id_map = {}  # symbol_id -> symbol
    for acct in portfolio.accounts:
        for pos in acct.positions:
            if (
                pos.symbol_id > 0
                and pos.symbol in portfolio.holdings
                and portfolio.holdings[pos.symbol].quote_divisor is not None
            ):
                symbol_id_map[pos.symbol_id] = pos.symbol

    if not symbol_id_map:
        return

    # Fetch quotes in batches (Questrade allows up to ~100 at a time)
    symbol_ids = list(symbol_id_map.keys())
    client = clients[0]

    quote_trade_dates = {}
    quotes = client.get_quote(symbol_ids)
    for quote in quotes:
        symbol = quote.get("symbol", "")
        if symbol in portfolio.holdings:
            holding = portfolio.holdings[symbol]
            divisor = holding.quote_divisor
            if divisor is None:
                continue
            holding.bid_price = float(quote.get("bidPrice") or 0) / divisor
            holding.ask_price = float(quote.get("askPrice") or 0) / divisor
            holding.current_price = (
                float(quote.get("lastTradePrice") or 0) / divisor
                or holding.current_price
            )
            quote_trade_dates[symbol] = _get_quote_trade_date(quote)
            if quote_trade_dates[symbol]:
                holding.last_trade_day = quote_trade_dates[symbol].isoformat()

    # Fetch previous close for each symbol via daily candles.
    for symbol_id, symbol in symbol_id_map.items():
        if symbol in portfolio.holdings:
            holding = portfolio.holdings[symbol]
            try:
                prev_close = _get_prev_close_price(
                    client,
                    symbol_id,
                    exclude_date=quote_trade_dates.get(symbol),
                )
                prev_close /= holding.quote_divisor
            except requests.HTTPError as error:
                status = getattr(error.response, "status_code", None)
                if status == 404:
                    prev_close = holding.current_price
                elif status in RETRYABLE_HTTP_STATUSES:
                    prev_close = 0.0
                else:
                    raise
            except (requests.Timeout, requests.ConnectionError):
                prev_close = 0.0

            holding.prev_close_price = prev_close


def _allocation_values(portfolio: PortfolioSummary, values: dict | None = None) -> dict:
    """Group certificates by original term and bank-bound transit by destination."""
    values = (
        dict(values)
        if values is not None
        else {
            symbol: holding.value_cad for symbol, holding in portfolio.holdings.items()
        }
    )
    for symbol, holding in portfolio.holdings.items():
        group = holding.locked_bond_target
        if group and group != symbol:
            values[group] = values.get(group, 0.0) + values.pop(symbol)
    for progress in portfolio.transfer_progress:
        if progress.action == "DEPOSIT":
            # Count money already heading to savings toward that target, preventing
            # a second deposit recommendation caused solely by its travel time.
            amount = values.pop(progress.transit_symbol, 0.0)
            values[progress.symbol] = values.get(progress.symbol, 0.0) + amount
    return values


def get_current_allocations(
    portfolio: PortfolioSummary,
    usd_to_cad_rate: float,
    excluded_symbols: set | None = None,
) -> dict:
    """Calculate current allocation percentages for each holding (includes CAD/USD cash entries)."""
    holdings_value_cad = _allocation_values(portfolio)
    return calculate_allocations_for_values(
        holdings_value_cad=holdings_value_cad,
        total_value_cad=portfolio.total_value_cad,
        cash_cad_total=portfolio.cash_cad_total,
        cash_usd_total=portfolio.cash_usd_total,
        usd_to_cad_rate=usd_to_cad_rate,
        excluded_symbols=excluded_symbols,
    )


def calculate_accuracy(
    current_allocations: dict, targets: dict, *, unallocated_pct: float = 0.0
) -> float:
    """
    Calculate portfolio accuracy score.

    Accuracy = 100% - (sum of absolute drifts / 2)

    A perfectly balanced portfolio scores 100%.
    The division by 2 corrects for double-counting (overweight somewhere
    must equal underweight elsewhere).

    Args:
        current_allocations: Current allocation percentages by symbol.
        targets: Target allocation percentages by symbol.
        unallocated_pct: Household weight held in excluded securities.

    Returns:
        Accuracy score as a percentage (0-100).
    """
    all_symbols = current_allocations.keys() | targets.keys()
    total_abs_drift = unallocated_pct + sum(
        abs(current_allocations.get(s, 0.0) - targets.get(s, 0.0)) for s in all_symbols
    )

    return max(0.0, 100.0 - (total_abs_drift / 2.0))


def get_drifts(current_allocations: dict, targets: dict) -> dict:
    """Calculate drift for each symbol (current % - target %)."""
    all_symbols = current_allocations.keys() | targets.keys()
    return {
        s: current_allocations.get(s, 0.0) - targets.get(s, 0.0) for s in all_symbols
    }


def build_allocation_snapshot_from_values(
    holdings_value_cad: dict,
    cash_cad_total: float,
    cash_usd_total: float,
    total_value_cad: float,
    targets: dict,
    usd_to_cad_rate: float,
    excluded_symbols: set | None = None,
) -> AllocationSnapshot:
    """Build allocations, drifts, and accuracy from raw value inputs."""
    allocations = calculate_allocations_for_values(
        holdings_value_cad=holdings_value_cad,
        total_value_cad=total_value_cad,
        cash_cad_total=cash_cad_total,
        cash_usd_total=cash_usd_total,
        usd_to_cad_rate=usd_to_cad_rate,
        excluded_symbols=excluded_symbols,
    )
    # Holdings listed in transient_symbols still contribute unallocated value
    # to accuracy while the planner excludes them from trades.
    excluded_value = sum(
        holdings_value_cad.get(s, 0.0) for s in (excluded_symbols or ())
    )
    unallocated_pct = 100 * excluded_value / total_value_cad if total_value_cad else 0.0
    return AllocationSnapshot(
        allocations=allocations,
        drifts=get_drifts(allocations, targets),
        accuracy=calculate_accuracy(
            allocations, targets, unallocated_pct=unallocated_pct
        ),
        total_value_cad=total_value_cad,
    )


def build_allocation_snapshot(
    portfolio: PortfolioSummary,
    targets: dict,
    usd_to_cad_rate: float,
    excluded_symbols: set | None = None,
) -> AllocationSnapshot:
    """Build allocations, drifts, and accuracy from a portfolio."""
    holdings_value_cad = _allocation_values(portfolio)
    return build_allocation_snapshot_from_values(
        holdings_value_cad=holdings_value_cad,
        cash_cad_total=portfolio.cash_cad_total,
        cash_usd_total=portfolio.cash_usd_total,
        total_value_cad=portfolio.total_value_cad,
        targets=targets,
        usd_to_cad_rate=usd_to_cad_rate,
        excluded_symbols=excluded_symbols,
    )


def simulate_rebalance(
    portfolio,
    trades: list,
    targets: dict,
    usd_to_cad_rate: float,
    hidden_symbols: set | None = None,
    *,
    conversions=None,
    dlr_quotes=None,
    fee_cad: float = 0.0,
) -> AllocationSnapshot:
    """Project what the portfolio allocation would look like after applying trades."""
    projected_holdings_value_cad = {
        symbol: holding.value_cad for symbol, holding in portfolio.holdings.items()
    }
    impacts = build_account_trade_impacts(trades)
    cash = {
        acct.number: net_account_cash(acct, impacts.get(acct.number))
        for acct in portfolio.accounts
    }
    if conversions is None:
        # Intermediate rounds fund only the shortfall in the account placing the order.
        for number in impacts:
            funds = cash[number]
            if funds.usd < 0 and funds.cad > 0:
                spent, received = cad_to_usd_conversion_for_target(
                    funds.cad, -funds.usd, usd_to_cad_rate, fee_cad, dlr_quotes
                )
                funds.cad -= spent
                funds.usd += received
            elif funds.cad < 0 and funds.usd > 0:
                spent, received = usd_to_cad_conversion_for_target(
                    funds.usd, -funds.cad, usd_to_cad_rate, fee_cad, dlr_quotes
                )
                funds.usd -= spent
                funds.cad += received
    else:
        # The final report also includes whole-share sweeps of stranded currency.
        for conversion in conversions:
            funds = cash[conversion.account_number]
            if conversion.direction == "CAD_TO_USD":
                funds.cad -= conversion.source_amount + conversion.fee
                funds.usd += conversion.target_amount
            else:
                funds.usd -= conversion.source_amount
                funds.cad += conversion.target_amount - conversion.fee
    projected_cash_cad = sum(f.cad for f in cash.values())
    projected_cash_usd = sum(f.usd for f in cash.values())

    marks = {
        (acct.number, p.symbol): p.market_value / p.quantity
        for acct in portfolio.accounts
        for p in acct.positions
        if p.quantity
    }
    for trade in trades:
        if trade.action in {"DEPOSIT", "WITHDRAW"}:
            if trade.in_progress:
                projected_holdings_value_cad[f"TRANSIT:{trade.symbol}"] -= (
                    trade.amount_cad
                )
                if trade.action == "DEPOSIT":
                    projected_holdings_value_cad[trade.symbol] += trade.amount_cad
            else:
                movement = (
                    trade.amount_cad if trade.action == "DEPOSIT" else -trade.amount_cad
                )
                projected_holdings_value_cad[trade.symbol] += movement
            continue
        if trade.quantity is None:
            projected_holdings_value_cad[trade.symbol] = (
                projected_holdings_value_cad.get(trade.symbol, 0.0)
                + trade.estimated_value
            )
            continue
        # Units change at their opening valuation; cash changes at bid or ask.
        mark = marks.get((trade.account_number, trade.symbol), trade.price)
        units = trade.quantity if trade.action == "BUY" else -trade.quantity
        projected_holdings_value_cad[trade.symbol] = projected_holdings_value_cad.get(
            trade.symbol, 0.0
        ) + to_cad(units * mark, trade.currency, usd_to_cad_rate)

    projected_total_value_cad = projected_cash_cad + (
        projected_cash_usd * usd_to_cad_rate
    )
    projected_total_value_cad += sum(projected_holdings_value_cad.values())

    return build_allocation_snapshot_from_values(
        holdings_value_cad=_allocation_values(portfolio, projected_holdings_value_cad),
        cash_cad_total=projected_cash_cad,
        cash_usd_total=projected_cash_usd,
        total_value_cad=projected_total_value_cad,
        targets=targets,
        usd_to_cad_rate=usd_to_cad_rate,
        excluded_symbols=hidden_symbols,
    )
