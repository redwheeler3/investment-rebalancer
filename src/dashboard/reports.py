"""Read closed-year reports using the same calculations as the migration checks."""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from math import prod

from sqlalchemy import Engine, text

from src.dashboard.closed_years import (
    AccountHistory,
    historical_result,
    load_history,
    seed_history,
)
from src.dashboard.performance import performance, time_weighted_return


def _compound(rates, years):
    if years <= 0 or None in rates:
        return None
    return prod(1 + rate for rate in rates) ** (1 / years) - 1


@dataclass(frozen=True)
class Account:
    key: int
    name: str
    number: str
    kind: str
    value: Decimal

    @property
    def owner_label(self):
        """Split only explicit display labels. These do not establish tax ownership."""
        return self.name.rpartition(" · ")[0]

    @property
    def account_label(self):
        return self.name.rpartition(" · ")[2]


@dataclass
class Reports:
    history: dict[str, AccountHistory]
    accounts: dict[int, Account]
    through: int
    marks: dict[date, dict[str, Decimal]] = field(default_factory=dict)
    benchmarks: dict[int, tuple[float, float]] = field(default_factory=dict)

    @classmethod
    def load(cls, engine: Engine):
        with engine.connect() as db:
            history = load_history(db)
            through = db.execute(
                text("SELECT through_year FROM performance_source")
            ).scalar_one()
            rows = db.execute(
                text("""
                SELECT a.id,a.label,a.kind,b.number,a.savings_key
                FROM reporting_account a LEFT JOIN broker_account b ON b.id=a.broker_id
                WHERE a.kind <> 'insurance' ORDER BY a.id
            """)
            )
            accounts = {
                key: Account(
                    key,
                    label,
                    number or (savings or "").split(":")[-1],
                    kind,
                    history[label].balances[through][1],
                )
                for key, label, kind, number, savings in rows
            }
            return cls(history, accounts, through)

    def year_rows(self, account):
        label = self.accounts[account].name if account else None
        years = sorted(
            {
                year
                for item in self.accounts.values()
                if not account or item.key == account
                for year in self.history[item.name].balances
            }
        )
        return {
            year: historical_result(self.history, label=label, year=year)
            for year in years
        }

    def entries(self, account):
        return sorted(
            (day, item.key, source_row, amount)
            for item in self.accounts.values()
            if not account or item.key == account
            for source_row, (day, amount) in self.history[item.name].flows.items()
        )

    def policies(self):
        """Use only the dated payment and cash-value evidence available at close."""
        for label, record in self.history.items():
            if record.kind == "insurance":
                yield {
                    "payments": sorted(record.flows.values(), reverse=True),
                    "closes": sorted(
                        (
                            (year, closing)
                            for year, (_, closing) in record.balances.items()
                        ),
                        reverse=True,
                    ),
                    "result": historical_result(self.history, label=label),
                }

    def performance_view(self, data, method):
        """Keep one set of dollar amounts when switching the return calculation."""
        rows = data["annual"]
        entries = [(day, value) for day, _, _, value in self.entries(data["account"])]
        twr = method == "twr"
        compare = twr and not data["account"] and bool(self.benchmarks)
        if twr:
            labels = [
                a.name
                for a in self.accounts.values()
                if not data["account"] or a.key == data["account"]
            ]
            marks = {
                day: sum(values[name] for name in labels)
                for day, values in self.marks.items()
                if all(name in values for name in labels)
            }
            for year, row in rows.items():
                flows = [(day, value) for day, value in entries if day.year == year]
                rate = time_weighted_return(row.opening, row.closing, flows, marks)
                rows[year] = replace(row, rate=rate)

        def trailing(length):
            start = self.through - length + 1
            if start not in rows or rows[start].opening <= 0:
                return None
            if length == 1:
                return rows[start].rate
            if twr:
                return _compound(
                    [rows[y].rate for y in range(start, self.through + 1)], length
                )
            return performance(
                date(start, 1, 1),
                date(self.through, 12, 31),
                rows[start].opening,
                rows[self.through].closing,
                entries,
                annualized=True,
            ).rate

        lifetime = data["lifetime"]
        lifetime_rate = lifetime.rate if lifetime else None
        if twr:
            # The first cash flow may predate the first annual observation.
            lifetime_rate = None
            if lifetime and entries and entries[0][0].year == min(rows):
                days = (date(self.through, 12, 31) - entries[0][0]).days
                lifetime_rate = _compound([r.rate for r in rows.values()], days / 365)

        lengths = (1, 3, 5, 10)
        horizons = {
            "YTD": None,
            **{f"{n} year" + ("s" if n > 1 else ""): trailing(n) for n in lengths},
            "Lifetime": lifetime_rate,
        }
        references = {}
        if compare:
            for idx, key in enumerate(
                ("Baseline without tactical deployment", "S&P 500 (CAD)")
            ):
                references[key] = (
                    [None]
                    + [
                        _compound(
                            [
                                self.benchmarks.get(y, (None, None))[idx]
                                for y in range(self.through - n + 1, self.through + 1)
                            ],
                            n,
                        )
                        for n in lengths
                    ]
                    + [None]
                )
        series = {
            y: [r.rate, *self.benchmarks.get(y, (None, None))] if compare else [r.rate]
            for y, r in rows.items()
        }
        rates = [r for values in series.values() for r in values if r is not None]
        low, high = min([0, *rates]), max([0, *rates])
        scale = 92 / (high - low or 1)
        data.update(
            method=method,
            horizons=horizons,
            references=references,
            series=series,
            scale=scale,
            zero=4 + high * scale,
        )

    def context(self, account, selected_year):
        selected = self.accounts.get(account)
        rows = self.year_rows(account)
        entries = self.entries(account)
        lifetime = historical_result(
            self.history, label=selected.name if selected else None
        )
        # Contributions before the first annual close belong on the lifetime line.
        net = sum(
            (value for day, _, _, value in entries if day.year < min(rows)), Decimal(0)
        )
        daily = defaultdict(Decimal)
        for day, _, _, amount in entries:
            daily[day] += amount
        chart = []
        for year, result in rows.items():
            steps = []
            for day, amount in daily.items():
                if day.year == year and amount:
                    net += amount
                    steps.append((day.isoformat(), str(net)))
            chart.append(
                {
                    "year": year,
                    "value": str(result.closing),
                    "net": str(net),
                    "steps": steps,
                }
            )
        years = sorted(set(rows) | {day.year for day, *_ in entries}, reverse=True)
        visible = [
            (day, self.accounts[key], amount)
            for day, key, _, amount in entries
            if selected_year == 0 or day.year == selected_year
        ]
        return {
            "accounts": self.accounts.values(),
            "has_savings": any(a.kind == "savings" for a in self.accounts.values()),
            "account": account,
            "selected": selected,
            "year": selected_year,
            "years": years,
            "through": self.through,
            "inception": entries[0][0].year if entries else min(rows),
            "annual": rows,
            "lifetime": lifetime,
            "chart": chart,
            "flows": visible,
            "net": sum((amount for _, _, amount in visible), Decimal(0)),
            "total": sum((item.value for item in self.accounts.values()), Decimal(0)),
        }


def seed_demo(engine):
    """Use the real database and return engine with deliberately fictional inputs."""
    accounts = {}
    for name, kind, balances, deposits in [
        (
            "Alex · TFSA",
            "investment",
            [26500, 43800, 41500, 57000, 71200, 85300, 101000],
            [25000, 9000, 5000, 6500, 7000, 7000, 7000],
        ),
        (
            "Alex · RRSP",
            "investment",
            [68000, 94400, 87000, 112000, 138000, 155000, 176000],
            [65000, 10000, 4000, 9000, 13000, 8000, 7000],
        ),
        (
            "Casey · Margin",
            "investment",
            [32000, 39500, 36000, 45400, 51100, 55900, 58300],
            [30000, 4000, 2500, 3300, 2000, 1700, -900],
        ),
        (
            "Casey · Savings",
            "savings",
            [10300, 11000, 12000, 12600, 13500, 15000, 16200],
            [10000, 400, 600, 0, 500, 900, 600],
        ),
    ]:
        record = AccountHistory(kind)
        previous = Decimal(0)
        for i, (balance, flow) in enumerate(zip(balances, deposits, strict=True)):
            year = 2020 + i
            if flow:
                record.flows[i + 1] = (date(year, 1 if not i else 4, 5), Decimal(flow))
            record.balances[year] = (previous, Decimal(balance))
            previous = Decimal(balance)
        accounts[name] = record
    accounts["Life insurance"] = AccountHistory(
        "insurance",
        {
            i + 1: (date(y, 4, 20), Decimal(10000))
            for i, y in enumerate(range(2022, 2027))
        },
        {
            y: (Decimal(opening), Decimal(closing))
            for y, opening, closing in [
                (2022, 0, 4500),
                (2023, 4500, 14200),
                (2024, 14200, 26000),
                (2025, 26000, 36500),
                (2026, 36500, 39850),
            ]
        },
    )
    with engine.begin() as db:
        seed_history(db, accounts, "synthetic", 2026)
        for key, name in enumerate(accounts, 1):
            if accounts[name].kind == "savings":
                db.execute(
                    text(
                        "UPDATE reporting_account SET savings_key='DEMO:40004040' WHERE label=:name"
                    ),
                    {"name": name},
                )
            elif accounts[name].kind == "investment":
                broker = db.execute(
                    text("INSERT INTO broker_account(number) VALUES (:number)"),
                    {"number": str(key * 10001010)},
                )
                db.execute(
                    text(
                        "UPDATE reporting_account SET broker_id=:id WHERE label=:name"
                    ),
                    {"id": broker.lastrowid, "name": name},
                )
    # Fictional marks before this seed's April 5 flows and CAD total returns.
    # Earlier years intentionally lack the observations needed for TWR.
    marks = {
        date(year, 4, 5): {
            name: record.balances[year][0] * Decimal(factor)
            for name, record in accounts.items()
            if record.kind != "insurance"
        }
        for year, factor in enumerate(("0.94", "1.07", "1.02", "0.97", "1.04"), 2022)
    }
    baseline_market = {
        2022: (-0.118, -0.142),
        2023: (0.125, 0.174),
        2024: (0.094, 0.143),
        2025: (0.072, 0.058),
        2026: (0.061, 0.093),
    }
    return marks, baseline_market
