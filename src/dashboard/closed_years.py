"""Verified cash flows and closed-year observations for historical performance.

The private converter supplies only dated amounts and balances. The database
stores both legs of transfers and keeps policy history out of household totals.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import Connection, text

from src.dashboard.performance import Performance, performance


@dataclass
class AccountHistory:
    kind: str
    # A source row distinguishes separate payments of the same amount on one day.
    flows: dict[int, tuple[date, Decimal]] = field(default_factory=dict)
    balances: dict[int, tuple[Decimal, Decimal]] = field(default_factory=dict)


def load_history(db: Connection) -> dict[str, AccountHistory]:
    """Read historical accounts with their source precision intact."""
    result = {}
    by_id = {}
    for key, label, kind in db.execute(
        text("SELECT id,label,kind FROM reporting_account")
    ):
        by_id[key] = result[label] = AccountHistory(kind)
    for key, row, day, amount in db.execute(
        text(
            "SELECT account_id,source_row,effective_day,amount_cad FROM historical_flow"
        )
    ):
        by_id[key].flows[row] = (date.fromisoformat(day), Decimal(amount))
    for key, year, opening, closing in db.execute(
        text("SELECT account_id,year,opening_cad,closing_cad FROM historical_balance")
    ):
        by_id[key].balances[year] = (Decimal(opening), Decimal(closing))
    return result


def _validate(account: AccountHistory, through: int):
    if not account.balances or max(account.balances) != through:
        raise ValueError("Missing final observation.")
    first = min(account.balances)
    for year in range(first, through + 1):
        if year not in account.balances:
            raise ValueError("Gap between annual observations.")
        opening, closing = account.balances[year]
        if not opening.is_finite() or not closing.is_finite():
            raise ValueError("Invalid annual balance.")
        if year > first and opening != account.balances[year - 1][1]:
            raise ValueError("Opening balance disagrees with previous close.")
    for day, amount in account.flows.values():
        if day.year > through or not amount.is_finite():
            raise ValueError("Invalid historical cash flow.")
        if account.kind == "insurance" and amount <= 0:
            raise ValueError("Expected a positive insurance payment.")


def seed_history(
    db: Connection, accounts: dict[str, AccountHistory], digest: str, through: int
) -> bool:
    """Insert once inside the caller's verification transaction. Return True on first load."""
    existing = db.execute(
        text("SELECT digest,through_year FROM performance_source")
    ).first()
    if existing is not None:
        if existing != (digest, through) or load_history(db) != accounts:
            raise ValueError(
                "Historical source or imported records changed. Reconcile before replacing."
            )
        return False
    if not accounts or not digest:
        raise ValueError("Missing historical source.")
    db.execute(
        text("INSERT INTO performance_source VALUES(1,:digest,:year)"),
        {"digest": digest, "year": through},
    )
    for label, account in accounts.items():
        _validate(account, through)
        key = db.execute(
            text("INSERT INTO reporting_account(label,kind) VALUES(:label,:kind)"),
            {"label": label, "kind": account.kind},
        ).lastrowid
        if account.flows:
            db.execute(
                text("INSERT INTO historical_flow VALUES(:id,:row,:day,:amount)"),
                [
                    {
                        "id": key,
                        "row": row,
                        "day": day.isoformat(),
                        "amount": str(amount),
                    }
                    for row, (day, amount) in account.flows.items()
                ],
            )
        db.execute(
            text("INSERT INTO historical_balance VALUES(:id,:year,:opening,:closing)"),
            [
                {
                    "id": key,
                    "year": year,
                    "opening": str(opening),
                    "closing": str(closing),
                }
                for year, (opening, closing) in account.balances.items()
            ],
        )
    if load_history(db) != accounts:
        raise ValueError("Saved history disagrees with the source.")
    return True


def historical_result(
    accounts: dict[str, AccountHistory],
    *,
    label: str | None = None,
    year: int | None = None,
) -> Performance | None:
    """Omit label for household, year for lifetime. Use combined flows for XIRR."""
    group = (
        [accounts[label]]
        if label is not None
        else [a for a in accounts.values() if a.kind != "insurance"]
    )
    if year is not None:
        group = [a for a in group if year in a.balances]
    if not group:
        return None
    flows = [entry for a in group for entry in a.flows.values()]
    if year is None:
        # Lifetime contributions can predate the first annual report.
        if not flows:
            return None
        for account in group:
            first = min(account.balances)
            if account.balances[first][0] and not any(
                day.year < first for day, _ in account.flows.values()
            ):
                # An opening balance alone cannot establish the inception date.
                return None
        start = min(day for day, _ in flows)
        end_year = max(group[0].balances)
        opening = Decimal(0)
    else:
        start = date(year, 1, 1)
        end_year = year
        opening = sum((a.balances[year][0] for a in group), Decimal(0))
    closing = sum((a.balances[end_year][1] for a in group), Decimal(0))
    return performance(
        start, date(end_year, 12, 31), opening, closing, flows, annualized=year is None
    )
