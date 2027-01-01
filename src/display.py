"""
Terminal display module.

Pretty-prints portfolio status, allocation drift, and trade recommendations
using the Rich library.
"""

from datetime import UTC, date, datetime
from textwrap import wrap

from rich import box
from rich.align import Align
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from src.portfolio import get_account_positions_value_cad, get_account_total_value_cad
from src.report_builder import build_execution_plan, trade_order_key

console = Console()

# Shared constants
_CASH_SYMBOLS = {"CAD", "USD"}


def _section(title: str) -> None:
    """Center report headings independently of the width of their contents."""
    console.print(Text(title, style="bold cyan"), justify="center")


def _table(title: str | None = None) -> Table:
    """Reserve table titles for individual steps within a section."""
    return Table(
        title=title, title_style="bold", box=box.ROUNDED, header_style="bold magenta"
    )


def _print_table(table: Table) -> None:
    console.print(table, justify="center")
    console.print()


def _normalize_amount(amount: float) -> float:
    """Avoid distracting negative zero values in terminal output."""
    return 0.0 if abs(amount) < 0.005 else amount


def _format_money(amount: float, currency: str = "CAD") -> str:
    """Format a money amount with an explicit currency prefix."""
    amount = _normalize_amount(amount)
    prefix = "US$" if currency == "USD" else "$"
    return f"{prefix}{amount:,.2f}"


def _format_money_colored(
    amount: float, currency: str = "CAD", positive_style: str = ""
) -> str:
    """Format a money amount, rendering negative values in red.

    Positive/zero values use ``positive_style`` (empty for default color).
    """
    text = _format_money(amount, currency)
    style = "red" if _normalize_amount(amount) < 0 else positive_style
    return f"[{style}]{text}[/{style}]" if style else text


def _format_shares(quantity: float) -> str:
    """Format a share quantity for display."""
    return f"{int(quantity):,}" if quantity == int(quantity) else f"{quantity:,.2f}"


def _format_signed_change(change: float, pct: float) -> str:
    """Format a signed change with matching arrow, color, and percentage.

    Used consistently across all change indicators: portfolio value,
    all-time high, and per-holding Day P&L.
    """
    if change >= 0:
        color = "green"
        arrow = "▲"
        sign = "+"
    else:
        color = "red"
        arrow = "▼"
        sign = "-"

    return (
        f"[{color}]{arrow} {sign}${abs(change):,.2f} ({sign}{abs(pct):.1f}%)[/{color}]"
    )


def _format_account_label(owner: str, account_type: str, account_number: str) -> str:
    """Format a standard account label used across multiple tables."""
    return f"{owner} {account_type} ({account_number})"


def _format_symbol(symbol: str, external_symbols) -> str:
    if symbol in external_symbols:
        provider, identifier = symbol.split(":", 1)
        return f"{provider}:...{identifier[-4:]}"
    return symbol


def _external_account_label(symbol, balance):
    return f"{balance.display_name} {balance.account_type} (…{symbol[-4:]})"


def _transfer_value_rows(portfolio):
    """Yield external valuation adjustments, separate from reported balances."""
    for progress in portfolio.transfer_progress:
        if progress.in_transit_cad:
            yield "Cash in transit", "Transit", progress.symbol, progress.in_transit_cad
        if progress.source_offset_cad:
            yield (
                "Awaiting export",
                "Adjustment",
                progress.symbol,
                -progress.source_offset_cad,
            )


def _partition_symbols(allocations: dict, targets: dict, drifts: dict):
    """Split symbols into stocks (sorted by drift) and cash (sorted alphabetically)."""
    all_symbols = allocations.keys() | targets.keys()
    stocks = sorted(
        [
            s
            for s in all_symbols
            if s not in _CASH_SYMBOLS and not s.startswith("TRANSIT:")
        ],
        key=lambda s: drifts.get(s, 0.0),
        reverse=True,
    )
    cash = sorted(s for s in all_symbols if s in _CASH_SYMBOLS)
    return stocks, cash


def _add_drift_row(
    table,
    symbol: str,
    value_pct: float,
    target: float,
    drift: float,
    tolerance_pct: float,
):
    """Add an allocation/drift row using the configured drift tolerance."""
    if abs(drift) < tolerance_pct:
        drift_style = "dim"
        status = "[green]OK[/green]"
    elif drift > 0:
        drift_style = "red"
        status = "[red]OVER[/red]"
    else:
        drift_style = "yellow"
        status = "[yellow]UNDER[/yellow]"
    table.add_row(
        symbol,
        f"{target:.1f}%",
        f"{value_pct:.1f}%",
        Text(f"{drift:+.1f}%", style=drift_style),
        status,
    )


def display_header():
    """Display the application header."""
    now = datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M")
    header = Text()
    header.append("PORTFOLIO REBALANCER", style="bold cyan")
    header.append(f"  —  {now}", style="dim")
    console.print()
    console.print(
        Panel(header, box=box.DOUBLE, style="cyan", expand=False), justify="center"
    )
    console.print()


def display_holdings_summary(portfolio, usd_to_cad_rate: float):
    """Display aggregated portfolio holdings — total shares and value per symbol."""
    _section("Portfolio Holdings")
    table = _table()

    table.add_column("Symbol", style="bold")
    table.add_column("Shares", justify="right")
    table.add_column("Price", justify="right")
    table.add_column("Value (CAD)", justify="right")
    table.add_column("Priced holdings P&L (CAD)", justify="right")

    # Collect holdings sorted alphabetically
    total_day_pnl_cad = 0.0
    total_value_for_pct = 0.0
    rows = []
    transit_symbols = {
        progress.transit_symbol for progress in portfolio.transfer_progress
    }
    for symbol in sorted(portfolio.holdings.keys()):
        if symbol in portfolio.external_balances or symbol in transit_symbols:
            continue
        holding = portfolio.holdings[symbol]
        qty = holding.total_quantity
        price = holding.current_price
        currency = holding.currency
        value_cad = holding.value_cad
        prev_close = holding.prev_close_price

        price_str = _format_money(price, currency)
        qty_str = _format_shares(qty)

        # Calculate day P&L (from previous close)
        if prev_close > 0:
            price_change = price - prev_close
            change_pct = (price_change / prev_close) * 100.0
            day_pnl_native = price_change * qty
            day_pnl_cad = (
                day_pnl_native * usd_to_cad_rate
                if currency == "USD"
                else day_pnl_native
            )
            prev_value_cad = (
                prev_close * qty * (usd_to_cad_rate if currency == "USD" else 1.0)
            )
        else:
            change_pct = 0.0
            day_pnl_cad = 0.0
            prev_value_cad = 0.0

        total_day_pnl_cad += day_pnl_cad
        total_value_for_pct += prev_value_cad
        pnl_str = (
            _format_signed_change(day_pnl_cad, change_pct)
            if prev_close > 0
            else "Unavailable"
        )

        rows.append((symbol, qty_str, price_str, value_cad, pnl_str))

    for symbol, qty_str, price_str, value_cad, pnl_str in rows:
        table.add_row(
            symbol,
            qty_str,
            price_str,
            _format_money(value_cad),
            pnl_str,
        )

    # Add cash rows
    table.add_section()
    if portfolio.cash_cad_total != 0:
        table.add_row(
            "Cash CAD",
            "",
            "",
            _format_money(portfolio.cash_cad_total),
            "",
        )
    if portfolio.cash_usd_total != 0:
        cash_usd_cad = portfolio.cash_usd_total * usd_to_cad_rate
        table.add_row(
            "Cash USD",
            "",
            _format_money(portfolio.cash_usd_total, "USD"),
            _format_money(cash_usd_cad),
            "",
        )

    if portfolio.external_balances:
        table.add_section()
        for symbol, balance in sorted(portfolio.external_balances.items()):
            table.add_row(
                _external_account_label(symbol, balance),
                "",
                "",
                _format_money(balance.balance_cad),
                "",
            )
        for label, _kind, symbol, value in _transfer_value_rows(portfolio):
            table.add_row(
                f"{label} (...{symbol[-4:]})", "", "", _format_money_colored(value), ""
            )

    # Total row
    total_change_pct = (
        (total_day_pnl_cad / total_value_for_pct * 100.0)
        if total_value_for_pct > 0
        else 0.0
    )
    table.add_section()
    table.add_row(
        "[bold]Total[/bold]",
        "",
        f"[dim]USD/CAD {usd_to_cad_rate:.4f}[/dim]",
        f"[bold green]{_format_money(portfolio.total_value_cad)}[/bold green]",
        f"[bold]{_format_signed_change(total_day_pnl_cad, total_change_pct)}[/bold]",
    )

    _print_table(table)


def _summary_row(label: str, value: str, summary: Table | None) -> None:
    """Keep labels and values aligned when the summary is rendered as a group."""
    if summary is None:
        console.print(f"[bold]{label}[/bold]  {value}", justify="center")
    else:
        summary.add_row(label, value)


def display_all_time_high(ath, portfolio_value: float, *, summary: Table | None = None):
    """Display the all-time high portfolio value with drawdown indicator."""
    if ath is None:
        return

    change = (
        "[green]🎉 NEW ATH (today!)[/green]"
        if ath.is_new_ath
        else _format_signed_change(portfolio_value - ath.value, ath.drawdown_pct)
    )
    _summary_row(
        "All-Time High:", f"${ath.value:,.2f}  {change}  ({ath.date})", summary
    )


def _compute_portfolio_day_pnl(
    portfolio, usd_to_cad_rate: float
) -> tuple[float, float]:
    """Compute total portfolio Day P&L and percentage from previous close prices.

    Returns (total_pnl_cad, total_change_pct).
    """
    total_day_pnl_cad = 0.0
    total_prev_value_cad = 0.0

    for holding in portfolio.holdings.values():
        prev_close = holding.prev_close_price
        if prev_close > 0:
            price_change = holding.current_price - prev_close
            qty = holding.total_quantity
            fx = usd_to_cad_rate if holding.currency == "USD" else 1.0
            total_day_pnl_cad += price_change * qty * fx
            total_prev_value_cad += prev_close * qty * fx

    total_change_pct = (
        (total_day_pnl_cad / total_prev_value_cad * 100.0)
        if total_prev_value_cad > 0
        else 0.0
    )
    return total_day_pnl_cad, total_change_pct


def display_daily_change(
    portfolio_value: float,
    day_pnl_cad: float,
    day_pnl_pct: float,
    *,
    summary: Table | None = None,
):
    """Display the current portfolio value with day-over-day change from previous close."""
    value = f"${portfolio_value:,.2f}"
    if day_pnl_cad or day_pnl_pct:
        value += f"  {_format_signed_change(day_pnl_cad, day_pnl_pct)}"
    _summary_row("Portfolio Value:", value, summary)


def _format_compact_money(amount: float) -> str:
    """Format large money values compactly for chart labels."""
    amount = _normalize_amount(amount)
    absolute_amount = abs(amount)

    if absolute_amount >= 1_000_000_000:
        return f"${amount / 1_000_000_000:.2f}B"
    if absolute_amount >= 1_000_000:
        return f"${amount / 1_000_000:.2f}M"
    if absolute_amount >= 1_000:
        return f"${amount / 1_000:.1f}K"
    return f"${amount:,.0f}"


def _append_wrapped_line(lines: list[str], text: str, width: int) -> None:
    """Append text to the output, wrapped to the target width when needed."""
    wrapped = wrap(text, width=width) or [""]
    lines.extend(wrapped)


def _iter_month_starts(start_date: date, end_date: date):
    """Yield the first day of each month from start_date's month through end_date."""
    current = date(start_date.year, start_date.month, 1)
    while current <= end_date:
        yield current
        if current.month == 12:
            current = date(current.year + 1, 1, 1)
        else:
            current = date(current.year, current.month + 1, 1)


def _determine_chart_height(console_height: int) -> int:
    """Choose a chart height so the full chart panel nearly fills the terminal height.

    We reserve rows for:
    - top and bottom panel borders (2)
    - x-axis baseline (1)
    - x-axis date labels (1)
    - spacer before stats (1)
    - Latest / Low / High lines (3)

    That fixed overhead totals 8 rows, so a panel that should occupy roughly
    ``console_height - 2`` rows leaves ``console_height - 10`` rows available
    for the actual plotted chart area.
    """
    reserved_rows = 8
    return max(4, console_height - reserved_rows - 2)


def _build_vertical_tick_labels(
    min_value: float, max_value: float, chart_height: int
) -> dict[int, str]:
    """Create evenly spaced Y-axis labels based on available chart height."""
    tick_count = max(3, min(6, (chart_height // 4) + 1))
    tick_labels = {}

    for tick_index in range(tick_count):
        row = (
            round(tick_index * (chart_height - 1) / (tick_count - 1))
            if tick_count > 1
            else 0
        )
        value = (
            max_value - ((max_value - min_value) * tick_index / (tick_count - 1))
            if tick_count > 1
            else max_value
        )
        tick_labels[row] = _format_compact_money(value)

    return tick_labels


def _month_tick_candidates(
    start_of_year: date, today: date, chart_width: int, total_days: int
) -> list[tuple[int, str]]:
    """Return month-start tick candidates mapped onto the chart width."""
    candidates = []
    used_positions = set()

    for tick_date in _iter_month_starts(start_of_year, today):
        x = (
            0
            if total_days == 0
            else round(
                ((tick_date - start_of_year).days * (chart_width - 1)) / total_days
            )
        )
        if x in used_positions:
            continue
        used_positions.add(x)
        candidates.append((x, tick_date.strftime("%b %d")))

    return candidates


def _tick_label_layout(
    ticks: list[tuple[int, str]], chart_width: int
) -> list[tuple[int, str]] | None:
    """Compute non-overlapping single-line positions for X-axis labels."""
    layout = []
    previous_end = -2

    for x, label in ticks:
        start = max(0, min(chart_width - len(label), x - (len(label) // 2)))
        end = start + len(label) - 1
        if start <= previous_end + 1:
            return None
        layout.append((start, label))
        previous_end = end

    return layout


def _select_horizontal_ticks(
    start_of_year: date, today: date, chart_width: int, total_days: int
) -> list[tuple[int, str]]:
    """Choose a subset of month-start labels that fits the chart width cleanly."""
    candidates = _month_tick_candidates(start_of_year, today, chart_width, total_days)
    if not candidates:
        return []

    for stride in range(1, len(candidates) + 1):
        selected = candidates[::stride]
        if candidates[-1] not in selected:
            selected.append(candidates[-1])

        deduped = []
        for tick in selected:
            if tick not in deduped:
                deduped.append(tick)

        if _tick_label_layout(deduped, chart_width) is not None:
            return deduped

    return [candidates[0]]


def display_year_to_date_chart(history_points: list, console_height: int | None = None):
    """Display a terminal chart of recorded year-to-date portfolio values."""
    if not history_points:
        return

    today = history_points[-1].date
    start_of_year = date(today.year, 1, 1)
    total_days = max(1, (today - start_of_year).days)
    values = [point.value for point in history_points]
    high_values = [point.high for point in history_points]
    min_value = min(values)
    max_value = max(high_values)
    midpoint_value = (min_value + max_value) / 2

    top_label = _format_compact_money(max_value)
    mid_label = _format_compact_money(midpoint_value)
    bottom_label = _format_compact_money(min_value)

    chart_height = _determine_chart_height(console_height or console.size.height)
    horizontal_padding = 1
    left_axis_width = max(len(top_label), len(mid_label), len(bottom_label))
    panel_inner_width = max(20, console.size.width - 4 - (horizontal_padding * 2))
    available_width = max(10, panel_inner_width - left_axis_width - 2)
    chart_width = min(total_days + 1, available_width)

    buckets = [[] for _ in range(chart_width)]
    for point in history_points:
        day_offset = (point.date - start_of_year).days
        x = 0 if total_days == 0 else round(day_offset * (chart_width - 1) / total_days)
        buckets[x].append(point)

    series = [bucket[-1] if bucket else None for bucket in buckets]
    value_span = max_value - min_value
    row_labels = _build_vertical_tick_labels(min_value, max_value, chart_height)
    left_axis_width = max(len(label) for label in row_labels.values())
    selected_ticks = _select_horizontal_ticks(
        start_of_year, today, chart_width, total_days
    )

    def value_to_row(value: float) -> int:
        if value_span == 0:
            return chart_height // 2
        scaled = (value - min_value) / value_span
        return chart_height - 1 - round(scaled * (chart_height - 1))

    grid = [[" " for _ in range(chart_width)] for _ in range(chart_height)]
    previous_plot = None

    fill_char = "░"

    for x, point in enumerate(series):
        if point is None:
            continue

        y = value_to_row(point.value)
        if previous_plot is not None:
            prev_x, prev_y = previous_plot
            dx = x - prev_x
            if dx > 1:
                for step in range(1, dx):
                    xi = prev_x + step
                    yi = round(prev_y + ((y - prev_y) * step / dx))
                    if grid[yi][xi] == " ":
                        grid[yi][xi] = fill_char

        grid[y][x] = fill_char
        previous_plot = (x, y)

    for x in range(chart_width):
        first_drawn_row = next(
            (row for row in range(chart_height) if grid[row][x] != " "), None
        )
        if first_drawn_row is None:
            continue
        for y in range(first_drawn_row + 1, chart_height):
            if grid[y][x] == " ":
                grid[y][x] = fill_char

    lines = []
    for row_index, row in enumerate(grid):
        label = row_labels.get(row_index, "")
        lines.append(f"{label:>{left_axis_width}} |{''.join(row)}")

    # The vertical axis occupies one column before the first data point.
    axis_chars = ["+"] + ["-"] * chart_width
    for x, _label in selected_ticks:
        if x:
            axis_chars[x + 1] = "+"
    lines.append(f"{'':>{left_axis_width}} {''.join(axis_chars)}")

    label_chars = [" " for _ in range(chart_width)]
    for start, label in _tick_label_layout(selected_ticks, chart_width) or []:
        # In early January the first date label can be wider than the plot.
        label_chars[start : start + len(label)] = label
    lines.append(f"{'':>{left_axis_width + 1}} {''.join(label_chars)}")

    lines.append("")
    _append_wrapped_line(
        lines, f"Latest {_format_money(history_points[-1].value)}", panel_inner_width
    )
    _append_wrapped_line(lines, f"Low {_format_money(min_value)}", panel_inner_width)
    _append_wrapped_line(lines, f"High {_format_money(max_value)}", panel_inner_width)

    _section("Year-to-Date Portfolio Value")
    panel = Panel(
        "\n".join(lines),
        box=box.ROUNDED,
        border_style="cyan",
        padding=(0, horizontal_padding),
        expand=False,
    )
    # Center the frame as a unit. Per-line justification shifts the plot's axes.
    console.print(Align.center(panel))
    console.print()


def display_accuracy(
    current_accuracy: float,
    projected_accuracy: float | None = None,
    *,
    summary: Table | None = None,
):
    """Display the portfolio accuracy score."""

    def score(value):
        color = "green" if value > 95 else "yellow" if value >= 90 else "red"
        return f"[{color}]{value:.1f}%[/{color}]"

    value = score(current_accuracy)
    if projected_accuracy is not None:
        value += f"  →  {score(projected_accuracy)}"
    _summary_row("Accuracy Score:", value, summary)


def _display_allocation_table(
    title: str,
    allocations: dict,
    targets: dict,
    value_column_name: str = "Current %",
    tolerance_pct: float = 0.1,
    external_symbols=(),
):
    """Display an allocation vs target table — shared by current and projected views."""
    # Calculate drifts inline
    all_symbols = allocations.keys() | targets.keys()
    drifts = {s: allocations.get(s, 0.0) - targets.get(s, 0.0) for s in all_symbols}

    _section(title)
    table = _table()
    table.add_column("Symbol", style="bold")
    table.add_column("Target %", justify="right")
    table.add_column(value_column_name, justify="right")
    table.add_column("Drift", justify="right")
    table.add_column("Status", justify="center")

    stock_symbols, cash_list = _partition_symbols(allocations, targets, drifts)

    for symbol in stock_symbols:
        _add_drift_row(
            table,
            _format_symbol(symbol, external_symbols),
            allocations.get(symbol, 0.0),
            targets.get(symbol, 0.0),
            drifts.get(symbol, 0.0),
            tolerance_pct,
        )

    if cash_list:
        table.add_section()
        for symbol in cash_list:
            _add_drift_row(
                table,
                _format_symbol(symbol, external_symbols),
                allocations.get(symbol, 0.0),
                targets.get(symbol, 0.0),
                drifts.get(symbol, 0.0),
                tolerance_pct,
            )

    _print_table(table)


def display_allocations(
    current_allocations: dict,
    targets: dict,
    tolerance_pct: float,
    external_symbols=(),
):
    """Display current vs target allocation table, sorted by drift ascending."""
    _display_allocation_table(
        title="Current vs Target Allocation",
        allocations=current_allocations,
        targets=targets,
        tolerance_pct=tolerance_pct,
        external_symbols=external_symbols,
    )


def display_redemptions(reviews):
    """Show redemption eligibility separately from orders funded in this run."""
    if not reviews:
        return
    _section("Redemption Eligibility")
    table = _table()
    for label in ("Account", "Symbol", "Eligible", "Next eligible", "Action"):
        table.add_column(label, justify="right" if label == "Eligible" else "left")
    for account, symbol, limit, units in reviews:
        held = sum(p.quantity for p in account.positions if p.symbol == symbol)
        action = (
            f"Redeem {units} mature units"
            if units
            else f"Sell blocked ({'payout delay' if limit.units else limit.reason})"
        )
        table.add_row(
            f"{account.owner} {account.account_type} (…{account.number[-4:]})",
            symbol,
            f"{limit.units} / {held:g}",
            str(limit.next_eligible or "—"),
            action,
        )
    _print_table(table)


def display_trades(trades: list, *, step: str | None = None):
    """Display recommended trades table, grouped by account with sells before buys."""
    trades = [trade for trade in trades if trade.action in {"BUY", "SELL"}]
    if step is None:
        _section("Recommended Trades")
    if not trades:
        console.print("[green]No trades recommended.[/green]", justify="center")
        console.print()
        return

    table = _table(step)
    table.add_column("Symbol", style="bold")
    table.add_column("Action", justify="center")
    table.add_column("Qty", justify="right")
    table.add_column("Price", justify="right")
    table.add_column("Est. Value", justify="right")
    table.add_column("Account")
    table.add_column("Note", style="dim")

    prev_account = None

    for trade in sorted(trades, key=trade_order_key):
        # Add a section divider between different accounts
        account_key = trade.account_number
        if prev_account is not None and prev_account != account_key:
            table.add_section()
        prev_account = account_key

        action_style = "green bold" if trade.action == "BUY" else "red bold"
        account_label = _format_account_label(
            trade.owner, trade.account_type, trade.account_number
        )

        table.add_row(
            trade.symbol,
            Text(trade.action, style=action_style),
            str(trade.quantity) if trade.quantity is not None else "—",
            _format_money(trade.price, trade.currency)
            if trade.price is not None
            else "—",
            _format_money(trade.estimated_value, trade.currency),
            account_label,
            trade.note,
        )

    _print_table(table)


def display_currency_conversions(
    conversions: list, *, waits: dict[str, str] | None = None
):
    """Display currency conversion instructions with DLR share details.
    Fee is built into the Amount column (added to CAD spend, subtracted from CAD received)."""
    if not conversions:
        return

    table = _table("Currency Conversions (Norbert's Gambit)")
    table.add_column("Account")
    table.add_column("Direction", justify="center")
    table.add_column("Buy", style="bold")
    table.add_column("Shares", justify="right")
    table.add_column("DLR Price", justify="right")
    table.add_column(
        "Incl. fee" if console.width < 100 else "Amount incl. fee", justify="right"
    )

    for conv in conversions:
        account_label = _format_account_label(
            conv.owner, conv.account_type, conv.account_number
        )

        if conv.direction == "CAD_TO_USD":
            source, target = "CAD", "USD"
            # Fee adds to the CAD you spend
            spent = _format_money(conv.source_amount + conv.fee)
            received = _format_money(conv.target_amount, "USD")
        else:
            source, target = "USD", "CAD"
            # Fee subtracts from the CAD you receive
            spent = _format_money(conv.source_amount, "USD")
            received = _format_money(conv.target_amount - conv.fee)

        shares_str = str(conv.dlr_shares) if conv.dlr_shares > 0 else "N/A"
        price_str = (
            _format_money(conv.dlr_price, source) if conv.dlr_price > 0 else "N/A"
        )
        if waits and conv.account_number in waits:
            account_label += "\n" + waits[conv.account_number]

        amount_str = (
            f"{spent}\n→ {received}"
            if console.width < 100
            else f"{spent} {source} -> {received} {target}"
        )
        table.add_row(
            account_label,
            f"{source} -> {target}",
            conv.dlr_symbol,
            shares_str,
            price_str,
            amount_str,
        )

    _print_table(table)


def display_transient_alerts(transient_alerts: list):
    """Display alerts for transient holdings excluded from rebalancing."""
    if not transient_alerts:
        return

    table = _table("Temporary Holdings")
    table.add_column("Account")
    table.add_column("Symbol", style="bold")
    table.add_column("Shares", justify="right")
    table.add_column("Status")
    for alert in transient_alerts:
        table.add_row(
            _format_account_label(
                alert.owner, alert.account_type, alert.account_number
            ),
            alert.symbol,
            _format_shares(alert.quantity),
            alert.note,
        )
    _print_table(table)


def display_account_summary(portfolio, usd_to_cad_rate: float):
    """Display brokerage and external accounts with a household total."""
    _section("Account Summary")
    table = _table()

    table.add_column("Account", style="bold")
    table.add_column("Type")
    table.add_column("Number")
    table.add_column("Total Value (CAD)", justify="right")
    table.add_column("Cash CAD", justify="right")
    table.add_column("Cash USD", justify="right")
    table.add_column("Positions", justify="center")

    # Track totals for the summary row
    total_positions_value_sum = 0.0
    total_value_sum = 0.0
    total_cash_cad_sum = 0.0
    total_cash_usd_sum = 0.0

    for acct in portfolio.accounts:
        # Count non-zero positions
        pos_count = sum(1 for p in acct.positions if p.quantity > 0)
        pos_symbols = ", ".join(
            sorted({p.symbol for p in acct.positions if p.quantity > 0})
        )

        # Calculate account values in CAD
        positions_value_cad = get_account_positions_value_cad(acct, usd_to_cad_rate)
        total_value_cad = get_account_total_value_cad(acct, usd_to_cad_rate)

        # Accumulate totals
        total_positions_value_sum += positions_value_cad
        total_value_sum += total_value_cad
        total_cash_cad_sum += acct.cash_cad
        total_cash_usd_sum += acct.cash_usd

        table.add_row(
            acct.owner,
            acct.account_type,
            acct.number,
            _format_money_colored(total_value_cad),
            _format_money_colored(acct.cash_cad),
            _format_money_colored(acct.cash_usd, "USD"),
            f"{pos_count} ({pos_symbols})" if pos_count > 0 else "0",
        )

    if portfolio.external_balances:
        table.add_section()
        for symbol, balance in sorted(portfolio.external_balances.items()):
            total_value_sum += balance.balance_cad
            table.add_row(
                balance.display_name,
                balance.account_type,
                f"…{symbol[-4:]}",
                _format_money(balance.balance_cad),
                "",
                "",
                "",
            )
        for label, kind, symbol, value in _transfer_value_rows(portfolio):
            total_value_sum += value
            table.add_row(
                label,
                kind,
                f"...{symbol[-4:]}",
                _format_money_colored(value),
                "",
                "",
                "",
            )

    # Add total row
    table.add_section()
    table.add_row(
        "[bold]Total[/bold]",
        "",
        "",
        f"[bold]{_format_money_colored(total_value_sum, positive_style='green')}[/bold]",
        f"[bold]{_format_money_colored(total_cash_cad_sum)}[/bold]",
        f"[bold]{_format_money_colored(total_cash_usd_sum, 'USD')}[/bold]",
        f"[bold]{_format_money_colored(total_positions_value_sum)}[/bold]",
    )

    _print_table(table)


def _awaiting_updates(portfolio):
    return [
        item
        for item in portfolio.transfer_progress
        if item.source_offset_cad > 0 or item.unposted_broker_cad
    ]


def display_external_transfers(
    portfolio, actions: list, *, include_progress=True
) -> None:
    """Show new instructions or tracked movements, including unposted cash once."""
    transfers = [
        action for action in actions if action.action in {"DEPOSIT", "WITHDRAW"}
    ]
    awaiting = _awaiting_updates(portfolio) if include_progress else []
    # A settled cycle can retain unused allowance internally without a report row.
    if not transfers and not awaiting:
        return
    symbols = {item.symbol for item in transfers + awaiting}
    names = {portfolio.external_balances[symbol].display_name for symbol in symbols}
    title = (
        f"{next(iter(names))} Transfers" if len(names) == 1 else "External Transfers"
    )
    table = _table(title)
    table.add_column("Direction")
    table.add_column("Amount CAD", justify="right")
    table.add_column("Status")
    unposted = {item.symbol: item.unposted_broker_cad for item in awaiting}
    for transfer in transfers:
        account_label = _format_account_label(
            transfer.owner, transfer.account_type, transfer.account_number
        )
        external_label = _external_account_label(
            transfer.symbol, portfolio.external_balances[transfer.symbol]
        )
        source, destination = (
            (account_label, external_label)
            if transfer.action == "DEPOSIT"
            else (external_label, account_label)
        )
        amount = transfer.amount_cad
        if transfer.in_progress and transfer.action == "DEPOSIT":
            # The cash-inferred portion is shown separately below.
            amount = max(0, round(amount - unposted.get(transfer.symbol, 0), 2))
        if amount > 0:
            table.add_row(
                f"{source} -> {destination}",
                _format_money(amount),
                "In transit" if transfer.in_progress else "Planned",
            )
    for item in awaiting:
        account_label = _format_account_label(
            item.owner, item.account_type, item.account_number
        )
        external = _external_account_label(
            item.symbol, portfolio.external_balances[item.symbol]
        )
        if item.unposted_broker_cad:
            outbound = item.action == "DEPOSIT"
            table.add_row(
                f"{account_label} -> {external}"
                if outbound
                else f"{external} -> {account_label}",
                _format_money(item.unposted_broker_cad),
                "Sent (awaiting activity)" if outbound else "Received",
            )
        if item.source_offset_cad > item.unposted_broker_cad:
            table.add_row(
                f"{external} -> {account_label}",
                _format_money(item.source_offset_cad - item.unposted_broker_cad),
                "Awaiting export",
            )
    _print_table(table)


def display_projected_allocations(
    projected_allocations: dict,
    targets: dict,
    tolerance_pct: float,
    external_symbols=(),
):
    """Display projected allocation table after trades, sorted by drift ascending."""
    if not projected_allocations:
        return

    _display_allocation_table(
        title="Projected Allocation (After Trades)",
        allocations=projected_allocations,
        targets=targets,
        value_column_name="Projected %",
        tolerance_pct=tolerance_pct,
        external_symbols=external_symbols,
    )


def display_tactical_posture(tactical_posture) -> None:
    """Display the tactical deployment panel when not at baseline.

    Only renders when the portfolio is in an active deployment regime.
    At baseline, nothing is displayed — the feature is invisible.
    """
    if tactical_posture is None:
        return
    if tactical_posture.regime == "baseline":
        return

    regime_label = tactical_posture.regime.replace("_", " ").title()

    lines = []
    lines.append(
        f"  [bold yellow]{regime_label}:[/bold yellow] "
        f"{tactical_posture.fixed_pct:.0f}% fixed / {tactical_posture.equity_pct:.0f}% equity"
    )
    lines.append(
        f"  [dim]Reference High:[/dim] "
        f"${tactical_posture.reference_high:,.2f} "
        f"[dim]({tactical_posture.reference_high_date})[/dim]"
    )
    lines.append(
        f"  [dim]Current:[/dim] "
        f"{tactical_posture.drawdown_from_reference_pct:+.1f}% from reference"
    )

    # Recovery triggers
    if tactical_posture.next_recovery_triggers:
        lines.append("")
        lines.append("  [dim]Recovery triggers:[/dim]")
        for trigger in tactical_posture.next_recovery_triggers:
            target_label = trigger["target_regime"].replace("_", " ").title()
            lines.append(
                f"    [green]→[/green] {trigger['drawdown_pct']:+.1f}% "
                f"(${trigger['dollar_value']:,.0f}) → "
                f"{target_label} ({trigger['fixed_pct']:.0f}% fixed)"
            )

    # Deploy trigger
    if tactical_posture.next_deploy_trigger:
        trigger = tactical_posture.next_deploy_trigger
        target_label = trigger["target_regime"].replace("_", " ").title()
        lines.append("  [dim]Deploy trigger:[/dim]")
        lines.append(
            f"    [red]→[/red] {trigger['drawdown_pct']:+.1f}% "
            f"(${trigger['dollar_value']:,.0f}) → "
            f"{target_label} ({trigger['fixed_pct']:.0f}% fixed)"
        )

    content = "\n".join(lines)
    panel = Panel(
        content,
        box=box.ROUNDED,
        border_style="cyan",
        expand=False,
    )
    _section("Tactical Deployment Active")
    console.print(panel, justify="center")
    console.print()


def display_execution_plan(
    portfolio, trades, conversions, transient_alerts, redemption_reviews
):
    """Render each nonempty stage in funding order, with reviews outside the orders."""
    plan = build_execution_plan(portfolio, trades, conversions)

    if transient_alerts or plan.in_progress or _awaiting_updates(portfolio):
        _section("In Progress")
        display_transient_alerts(transient_alerts)
        display_external_transfers(portfolio, plan.in_progress)
    display_redemptions(redemption_reviews)

    before = plan.withdrawals or plan.before_fx
    after = plan.after_fx or plan.deposits
    if not plan.orders and (before or after):
        _section("Funding and Transfers")
    elif before:
        _section("Before Trading")
    display_external_transfers(portfolio, plan.withdrawals, include_progress=False)
    display_currency_conversions(plan.before_fx, waits=plan.fx_waits)

    if plan.between_fx:
        _section("Recommended Trades")
        display_trades([t for t in plan.orders if t.action == "SELL"], step="Sell")
        display_currency_conversions(plan.between_fx, waits=plan.fx_waits)
        display_trades([t for t in plan.orders if t.action == "BUY"], step="Buy")
    elif plan.orders:
        display_trades(plan.orders)

    if after and plan.orders:
        _section("After Trading")
    display_currency_conversions(plan.after_fx, waits=plan.fx_waits)
    display_external_transfers(portfolio, plan.deposits, include_progress=False)
    if not plan.orders:
        display_trades([])


def display_full_report(
    portfolio,
    current_allocations: dict,
    targets: dict,
    accuracy: float,
    trades: list,
    currency_conversions: list,
    transient_alerts: list,
    usd_to_cad_rate: float,
    projected_accuracy: float | None = None,
    projected_allocations: dict | None = None,
    all_time_high=None,
    ytd_history: list | None = None,
    drift_trade_threshold_pct: float = 0.1,
    tactical_posture=None,
    *,
    redemption_reviews: list | None = None,
):
    """Display the complete rebalancing report."""
    day_pnl_cad, day_pnl_pct = _compute_portfolio_day_pnl(portfolio, usd_to_cad_rate)

    display_header()
    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold", no_wrap=True)
    summary.add_column()
    display_accuracy(accuracy, projected_accuracy, summary=summary)
    display_daily_change(
        portfolio.total_value_cad, day_pnl_cad, day_pnl_pct, summary=summary
    )
    display_all_time_high(all_time_high, portfolio.total_value_cad, summary=summary)
    _print_table(summary)
    display_tactical_posture(tactical_posture)
    display_year_to_date_chart(ytd_history or [])
    display_holdings_summary(portfolio, usd_to_cad_rate)
    display_account_summary(portfolio, usd_to_cad_rate)
    display_allocations(
        current_allocations,
        targets,
        drift_trade_threshold_pct,
        portfolio.external_balances,
    )
    display_execution_plan(
        portfolio, trades, currency_conversions, transient_alerts, redemption_reviews
    )
    display_projected_allocations(
        projected_allocations,
        targets,
        drift_trade_threshold_pct,
        portfolio.external_balances,
    )
