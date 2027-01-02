"""Read closed-year reports using the same calculations as the migration checks."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import Engine, text

from src.dashboard.closed_years import (
    AccountHistory,
    historical_result,
    load_history,
    seed_history,
)


@dataclass(frozen=True)
class Account:
    key: int
    name: str
    number: str
    kind: str
    value: Decimal


@dataclass
class Reports:
    history: dict[str, AccountHistory]
    accounts: dict[int, Account]
    through: int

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
        chart = []
        for year, result in rows.items():
            net += result.contributions
            chart.append({"year": year, "value": str(result.closing), "net": str(net)})
        years = sorted(set(rows) | {day.year for day, *_ in entries}, reverse=True)
        visible = [
            (day, self.accounts[key], amount)
            for day, key, _, amount in entries
            if selected_year == 0 or day.year == selected_year
        ]
        return {
            "accounts": self.accounts.values(),
            "account": account,
            "selected": selected,
            "year": selected_year,
            "years": years,
            "through": self.through,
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
            else:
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
