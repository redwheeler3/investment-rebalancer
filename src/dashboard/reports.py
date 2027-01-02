"""Read closed-year reports using the same calculations as the migration checks."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from math import prod

from sqlalchemy import Engine, text

from src.activity_history import broker_timestamp, closed_days
from src.broker_cash import BROKER_ZONE
from src.dashboard.activity_exports import HEADERS, load_activities, seed_activities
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
class BrokerCoverage:
    account: Account
    count: int = 0
    first: date | None = None
    last: date | None = None
    reads: list[tuple[datetime, datetime, datetime, str]] = field(default_factory=list)
    success: datetime | None = None
    gaps: set[date] = field(default_factory=set)


def _coverage(db, accounts, activity):
    """Export dates describe observed entries. Only journal reads establish coverage."""
    spans = {
        key: BrokerCoverage(a) for key, a in accounts.items() if a.kind == "investment"
    }
    for row in activity:
        span = spans[row["account_id"]]
        span.count += 1
        span.first = row["day"]
        span.last = span.last or row["day"]

    for key, observed, start, end, status in db.execute(
        text("""
        SELECT a.id, r.observed_at, r.start_at, r.end_at, r.status
        FROM activity_read r JOIN reporting_account a ON a.broker_id=r.account_id
        ORDER BY r.observed_at, r.id
    """)
    ):
        times = [
            broker_timestamp(t).astimezone(BROKER_ZONE) for t in (observed, start, end)
        ]
        spans[key].reads.append((*times, status))
    for span in spans.values():
        if not span.reads:
            continue
        first = min(start for _, start, _, _ in span.reads)
        last = max(end for _, _, end, _ in span.reads)
        span.gaps = set(closed_days(first, last))
        for observed, start, end, status in span.reads:
            if status == "ok":
                span.success = observed
                span.gaps.difference_update(closed_days(start, end))

    # A disputed revision may contain no activity rows at all.
    for key, day in db.execute(
        text("""
        WITH latest AS (
            SELECT r.account_id, max(d.id) AS revision
            FROM day_revision d JOIN activity_read r ON r.id=d.read_id
            GROUP BY r.account_id, d.broker_day
        )
        SELECT a.id, d.broker_day FROM latest l
        JOIN day_revision d ON d.id=l.revision
        JOIN reporting_account a ON a.broker_id=l.account_id
        WHERE d.disputed
    """)
    ):
        spans[key].gaps.add(date.fromisoformat(day))
    return spans


@dataclass
class Reports:
    history: dict[str, AccountHistory]
    accounts: dict[int, Account]
    through: int
    activity: list[dict]
    coverage: dict[int, BrokerCoverage]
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
            activity = load_activities(db)
            return cls(
                history, accounts, through, activity, _coverage(db, accounts, activity)
            )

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

    def transactions(self, account, year, kind):
        """Keep the broker evidence out of the independently verified flow totals."""
        entries = self.entries(account)
        years = {day.year for day, *_ in entries}
        rows = []
        net = None
        flows = Counter()
        if kind in ("all", "flows"):
            net = Decimal(0)
            for day, key, source_row, amount in reversed(entries):
                if year and day.year != year:
                    continue
                net += amount
                flows[key, day, amount] += 1
                rows.append(
                    {
                        "day": day,
                        "account": self.accounts[key],
                        "net": amount,
                        "currency": "CAD",
                        "activity_type": "Withdrawal" if amount < 0 else "Contribution",
                        "source": "Tracker",
                        "source_row": source_row,
                    }
                )
        for item in self.accounts.values():
            if not account or item.key == account:
                years.update(self.history[item.name].balances)
        for row in self.activity:
            key, day = row["account_id"], row["day"]
            if account and account != key:
                continue
            years.add(day.year)
            if year and day.year != year:
                continue
            if kind == "flows" or (kind == "trades" and not row["trade"]):
                continue
            if kind == "all":
                # Closed years use the verified CAD flows, including education grants.
                if (
                    row["activity_type"] in ("Deposits", "Withdrawals")
                    or row["action"] == "GRT"
                ):
                    continue
                # A referral credit can also be a recorded contribution. Preserve excess copies.
                match = key, day, row["net"]
                if (
                    row["activity_type"] == "Fees and rebates"
                    and row["currency"] == "CAD"
                    and row["description"].strip().upper()
                    in ("REFERRAL REWARD", "REFERRER REWARD")
                    and flows[match]
                ):
                    flows[match] -= 1
                    continue
            rows.append({**row, "account": self.accounts[key], "source": "Questrade"})
        if kind == "all":
            rows.sort(key=lambda row: row["day"], reverse=True)
        return {
            "accounts": self.accounts.values(),
            "account": account,
            "year": year,
            "has_savings": any(a.kind == "savings" for a in self.accounts.values()),
            "years": sorted(years, reverse=True),
            "through": self.through,
            "kind": kind,
            "rows": rows,
            "gaps": [
                span.account.name
                for key, span in self.coverage.items()
                if (not account or key == account)
                and any(
                    d.year <= self.through and (not year or d.year == year)
                    for d in span.gaps
                )
            ],
            "net": net,
        }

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
        return {
            "accounts": self.accounts.values(),
            "account": account,
            "selected": selected,
            "year": selected_year,
            "years": sorted(rows, reverse=True),
            "through": self.through,
            "inception": entries[0][0].year if entries else min(rows),
            "annual": rows,
            "lifetime": lifetime,
            "chart": chart,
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
        # fmt: off
        buy = ("2026-01-07", "2026-01-08", "Buy", "ACME", "Acme equity",
               "10", "24.125", "-241.25", "-1", "-242.25", "CAD", "10001010", "Trades", "Individual TFSA")
        seed_activities(db, [("demo", [
            HEADERS,
            ("2026-08-10", "2026-08-11", "Sell", "ACME", "Acme equity",
             "-12", "27.15", "325.80", "-1", "324.80", "CAD", "10001010", "Trades", "Individual TFSA"),
            ("2026-07-15", "2026-07-15", "", "NTH", "North fund distribution",
             "0", "0", "35", "0", "35", "USD", "30003030", "Dividends", "Individual margin"),
            ("2026-04-07", "2026-04-07", "EFT", "", "Withdrawal",
             "0", "0", "-900", "0", "-900", "CAD", "30003030", "Withdrawals", "Individual margin"),
            ("2026-04-06", "2026-04-06", "CON", "", "Contribution",
             "0", "0", "7000", "0", "7000", "CAD", "10001010", "Deposits", "Individual TFSA"),
            ("2026-04-06", "2026-04-06", "CON", "", "Contribution",
             "0", "0", "7000", "0", "7000", "CAD", "20002020", "Deposits", "Individual RRSP"),
            ("2026-03-11", "2026-03-12", "Sell", "NTH", "North fund",
             "-15", "42", "630", "-1", "629", "USD", "30003030", "Trades", "Individual margin"),
            ("2026-02-09", "2026-02-09", "BUY", "GIC3", "MAT 02/09/2029 3Y CPD",
             "1000", "100", "0", "0", "-1000", "CAD", "20002020", "Trades", "Individual RRSP"),
            buy, buy,
            ("2025-12-31", "2026-01-02", "Buy", "NTH", "North fund",
             "30", "40", "-1200", "0", "-1200", "USD", "30003030", "Trades", "Individual margin"),
            ("2025-06-09", "2025-06-10", "Buy", "ACME", "Acme equity",
             "5", "19", "-95", "0", "-95", "CAD", "10001010", "Trades", "Individual TFSA"),
        ])])
        # fmt: on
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
