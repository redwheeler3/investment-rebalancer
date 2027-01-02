"""Read reconciled broker snapshots without running the planner or touching live state."""

import json
from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import text

from src.dashboard.performance import performance
from src.fx_math import to_cad
from src.portfolio import day_values

ZERO = Decimal(0)
CENT = Decimal("0.01")


@dataclass
class Holding:
    symbol: str
    currency: str
    price: Decimal | None
    previous: Decimal | None
    traded: str | None
    quantity: Decimal = ZERO
    value: Decimal = ZERO

    @property
    def rate(self):
        if self.previous and self.price is not None:
            return self.price / self.previous - 1
        return None


@dataclass
class Balance:
    value: Decimal
    cad: Decimal = ZERO
    usd: Decimal = ZERO
    symbols: list[str] = field(default_factory=list)
    statement: str | None = None


def _money(value):
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Invalid snapshot amount.")
    return amount


def _check(actual, expected):
    if abs(actual - expected) > CENT:
        raise ValueError("Snapshot components do not reconcile.")


def _observe(series, day, value, high=None):
    # Later reads replace a day's value, but never erase its earlier peak.
    peak = value if high is None else max(value, high)
    if day in series:
        peak = max(peak, series[day][1])
    series[day] = value, peak


@dataclass
class Current:
    day: date
    observed: datetime
    fx: Decimal
    total: Decimal
    accuracy: Decimal | None
    balances: dict[int, Balance] = field(default_factory=dict)
    positions: dict[int, list] = field(default_factory=dict)
    adjustments: list = field(default_factory=list)
    daily: dict = field(default_factory=lambda: defaultdict(dict))
    flows: dict = field(default_factory=lambda: defaultdict(list))
    pending: set[int] = field(default_factory=set)

    @classmethod
    def load(cls, db, accounts, through, coverage):
        boundary = date(through, 12, 31)
        marks = db.execute(
            text("SELECT * FROM valuation ORDER BY observed_at,id")
        ).all()
        if not marks or date.fromisoformat(marks[-1].reporting_day) <= boundary:
            return None
        last = marks[-1]
        current = cls(
            date.fromisoformat(last.reporting_day),
            datetime.fromisoformat(last.observed_at).astimezone(
                ZoneInfo("America/Vancouver")
            ),
            _money(last.usd_to_cad),
            _money(last.total_cad),
            _money(last.accuracy) / 100 if last.accuracy is not None else None,
        )
        if current.fx <= 0:
            raise ValueError("Invalid snapshot exchange rate.")
        for day, value, high in db.execute(
            text("SELECT * FROM household_observation WHERE day<=:day"),
            {"day": last.reporting_day},
        ):
            _observe(
                current.daily[0], date.fromisoformat(day), _money(value), _money(high)
            )

        savings = {
            symbol: key
            for key, symbol in db.execute(
                text(
                    "SELECT id,savings_key FROM reporting_account WHERE kind='savings'"
                )
            )
        }
        for mark in marks:
            day = date.fromisoformat(mark.reporting_day)
            _observe(current.daily[0], day, _money(mark.total_cad))
            for symbol, item in json.loads(mark.external_json).items():
                if symbol not in savings:
                    raise ValueError("Unmapped savings account in valuation.")
                key = savings[symbol]
                value = _money(item["balance_cad"])
                _observe(current.daily[key], day, value)
                if mark.id == last.id:
                    current.balances[key] = Balance(
                        value, statement=item["last_transaction_date"]
                    )
                if day > boundary and abs(value - accounts[key].value) > CENT:
                    current.pending.update((0, key))
            transfers = json.loads(mark.transfers_json)
            if day > boundary and transfers:
                current.pending.add(0)
            if mark.id == last.id:
                for transfer in transfers:
                    for label, amount in (
                        ("Cash in transit", _money(transfer["in_transit_cad"])),
                        ("Awaiting statement", -_money(transfer["source_offset_cad"])),
                    ):
                        if amount:
                            current.adjustments.append((label, amount))

        for row in db.execute(
            text("""
            SELECT a.id AS key,v.reporting_day,b.* FROM account_valuation b
            JOIN valuation v ON v.id=b.valuation_id
            LEFT JOIN reporting_account a ON a.broker_id=b.account_id
            ORDER BY v.observed_at,v.id
        """)
        ):
            if row.key not in accounts:
                raise ValueError("Unmapped broker account in valuation.")
            value = _money(row.value_cad)
            _observe(
                current.daily[row.key], date.fromisoformat(row.reporting_day), value
            )
            if row.valuation_id != last.id:
                continue
            positions = json.loads(row.positions_json, parse_float=Decimal)
            current.positions[row.key] = positions
            balance = Balance(
                value,
                _money(row.cash_cad),
                _money(row.cash_usd),
                sorted(p["symbol"] for p in positions),
            )
            calculated = balance.cad + balance.usd * current.fx
            for p in positions:
                if p["currency"] not in ("CAD", "USD") or _money(p["quantity"]) <= 0:
                    raise ValueError("Invalid position in valuation.")
                calculated += to_cad(
                    _money(p["market_value"]), p["currency"], current.fx
                )
            _check(calculated, value)
            current.balances[row.key] = balance
        if accounts.keys() != current.balances.keys():
            raise ValueError("Incomplete account snapshot.")
        _check(
            sum(b.value for b in current.balances.values())
            + sum(amount for _, amount in current.adjustments),
            current.total,
        )
        current._cash_flows(db, boundary, coverage)
        return current

    def _cash_flows(self, db, boundary, coverage):
        # The saved overlap is provisional until subsequent reads confirm late postings.
        for key, span in coverage.items():
            intervals = [
                (start, end) for _, start, end, status in span.reads if status == "ok"
            ]
            if (
                not intervals
                or min(start for start, _ in intervals).date()
                > boundary + timedelta(days=1)
                or max(end for _, end in intervals).date() < self.day
                or any(boundary < day <= self.day for day in span.gaps)
            ):
                self.pending.update((0, key))
        for key, day, kind, action, currency, net, quantity in db.execute(
            text("""
            SELECT a.id,b.broker_day,b.type,b.action,b.currency,b.net,b.quantity
            FROM current_activity b JOIN reporting_account a ON a.broker_id=b.account_id
            WHERE b.broker_day>:start AND b.broker_day<=:end
        """),
            {"start": boundary.isoformat(), "end": self.day.isoformat()},
        ):
            if kind not in ("Deposits", "Withdrawals", "Transfers") and action != "GRT":
                continue
            if currency != "CAD" or _money(quantity):
                self.pending.update((key, 0))
                continue
            for target in (key, 0):
                self.flows[target].append((date.fromisoformat(day), _money(net)))

    def overview(self, data, entries):
        key = data["account"]
        value = self.balances[key].value if key else self.total
        holdings = {}
        extras = []
        cad = usd = ZERO
        for account in data["accounts"]:
            if key and account.key != key:
                continue
            b = self.balances[account.key]
            cad += b.cad
            usd += b.usd
            if account.kind == "savings":
                extras.append((account.account_label, b.value, None))
            for p in self.positions.get(account.key, ()):
                symbol = p["symbol"]
                item = holdings.setdefault(
                    symbol,
                    Holding(
                        symbol,
                        p["currency"],
                        _money(p["price"]) if p.get("price") is not None else None,
                        _money(p["previous"]) if p.get("previous") else None,
                        p.get("last_trade_day"),
                    ),
                )
                if item.currency != p["currency"]:
                    raise ValueError("Mixed currencies for one holding.")
                item.quantity += _money(p["quantity"])
                item.value += to_cad(_money(p["market_value"]), item.currency, self.fx)
        if cad:
            extras.append(("Cash CAD", cad, None))
        if usd:
            extras.append(("Cash USD", usd * self.fx, usd))
        if not key:
            extras.extend((name, v, None) for name, v in self.adjustments)
        change = previous = ZERO
        positions = []
        for item in sorted(holdings.values(), key=lambda h: h.symbol):
            profit = None
            if item.rate is not None:
                profit, prior = day_values(
                    item.price, item.previous, item.quantity, item.currency, self.fx
                )
                change += profit
                previous += prior
            positions.append((item, profit))
        _check(
            sum(item.value for item, _ in positions) + sum(v for _, v, _ in extras),
            value,
        )
        mix = [(h.symbol, h.value) for h, _ in positions]
        mix.extend((name, v) for name, v, _ in extras)
        opening = data["annual"][data["through"]].closing
        current_flows = self.flows.get(key, [])
        supported = key not in self.pending and self.day.year == data["through"] + 1
        ytd = None
        if supported:
            ytd = performance(
                date(self.day.year, 1, 1), self.day, opening, value, current_flows
            )
            if data["lifetime"]:
                all_flows = [
                    (day, amount) for day, _, _, amount in entries
                ] + current_flows
                data["lifetime"] = performance(
                    all_flows[0][0], self.day, ZERO, value, all_flows, annualized=True
                )
        observations = self.daily[key]
        peaks = {
            date(y, 12, 31): result.closing for y, result in data["annual"].items()
        }
        for day, (_, high) in observations.items():
            peaks[day] = max(peaks.get(day, high), high)
        peak_day = max(peaks, key=peaks.get)
        high = peaks[peak_day]
        data.update(
            current=self,
            value=value,
            total=self.total,
            holdings=positions,
            extras=extras,
            day_change=change if previous else None,
            day_rate=change / previous if previous else None,
            mix=sorted(mix, key=lambda pair: pair[1], reverse=True),
            ytd=ytd,
            peak_day=peak_day,
            peak=high,
            drawdown=value - high,
            cash_cad=sum(b.cad for b in self.balances.values()),
            cash_usd=sum(b.usd for b in self.balances.values()),
            quote_dates=sorted({h.traded for h, _ in positions if h.traded}),
        )


def growth_series(data, entries):
    """Merge dated marks, keeping the verified Dec 31 closes authoritative."""
    current = data.get("current")
    key = data["account"]
    boundary = date(data["through"], 12, 31)
    latest = current.day if data.get("ytd") else boundary
    annual = {date(y, 12, 31): res.closing for y, res in data["annual"].items()}
    values = {}
    if current:
        values.update(
            (day, mark)
            for day, mark in current.daily[key].items()
            if min(annual) <= day <= latest
        )
    for day, close in annual.items():
        _observe(values, day, close)

    daily = defaultdict(Decimal)
    for day, _, _, amount in entries:
        daily[day] += amount
    if current:
        for day, amount in current.flows.get(key, ()):
            daily[day] += amount
    pending = sorted(daily.items(), reverse=True)
    net = ZERO
    points = []
    for day, (value, high) in sorted(values.items()):
        steps = []
        while pending and pending[-1][0] <= day:
            effective, amount = pending.pop()
            net += amount
            if amount and points:
                steps.append((effective.isoformat(), str(net)))
        points.append(
            {
                "date": day.isoformat(),
                "year": day.year,
                "annual": day in annual,
                "value": str(value),
                "net": str(net),
                "high": str(high),
                "steps": steps,
            }
        )

    ranges = {}
    if latest > boundary:
        ranges["YTD"] = boundary.isoformat()
    for months, label in [
        (1, "1M"),
        (3, "3M"),
        (12, "1"),
        (36, "3"),
        (60, "5"),
        (120, "10"),
    ]:
        year, month = divmod(latest.year * 12 + latest.month - 1 - months, 12)
        start = date(year, month + 1, min(latest.day, monthrange(year, month + 1)[1]))
        if start in values:
            ranges[label] = start.isoformat()
        elif months >= 12:
            # With annual-only evidence, offer complete calendar years and show the dates.
            start = date(boundary.year - months // 12, 12, 31)
            if start in annual:
                ranges[label] = start.isoformat()
    data.update(chart=points, ranges=ranges)
