"""Rehearse a closed-year batch of Questrade Activities with confirmed accounts."""

import re
from datetime import date
from decimal import Decimal

from sqlalchemy import Connection, text

HEADERS = (
    "Transaction Date",
    "Settlement Date",
    "Action",
    "Symbol",
    "Description",
    "Quantity",
    "Price",
    "Gross Amount",
    "Commission",
    "Net Amount",
    "Currency",
    "Account #",
    "Activity Type",
    "Account Type",
)


def _day(value):
    return date.fromisoformat(value.removesuffix(" 12:00:00 AM")).isoformat()


def _row(values):
    (
        day,
        settlement,
        action,
        symbol,
        description,
        *amounts,
        currency,
        _,
        kind,
        account_type,
    ) = values
    day, settlement = _day(day), _day(settlement)
    if not all(
        re.fullmatch(r"-?[0-9]{1,16}(?:\.[0-9]{1,10})?", str(n)) for n in amounts
    ):
        raise ValueError
    numbers = [Decimal(str(n)) for n in amounts]
    if currency not in ("CAD", "USD"):
        raise ValueError
    if not kind or not account_type or not description:
        raise ValueError
    if kind == "Trades":
        quantity, _, gross, fee, net = numbers
        buy = action.upper() == "BUY"
        if not symbol or action.upper() not in ("BUY", "SELL") or settlement < day:
            raise ValueError
        if not quantity or (quantity > 0) != buy:
            raise ValueError
        # A GIC purchase can report zero gross and debit the principal in net.
        gic = (
            buy
            and gross == fee == 0
            and net < 0
            and re.search(r"MAT\s+\d+/\d+/\d+.*\d+Y\s+CPD", description, re.IGNORECASE)
        )
        if not gic and abs(gross + fee - net) > Decimal("0.005"):
            raise ValueError
    return (
        day,
        settlement,
        action or "",
        symbol or "",
        description,
        *map(str, numbers),
        currency,
        kind,
        account_type,
    )


def seed_activities(db: Connection, exports) -> int:
    """Verify the whole batch on replay. Each account has one approved export."""
    accounts = dict(
        db.execute(
            text("""
        SELECT b.number,a.id FROM reporting_account a
        JOIN broker_account b ON b.id=a.broker_id
    """)
        )
        .tuples()
        .all()
    )
    through = db.execute(
        text("SELECT through_year FROM performance_source")
    ).scalar_one()
    sources = {}
    batch = []
    for digest, rows in dict(exports).items():
        if not digest or len(rows) < 2 or tuple(rows[0]) != HEADERS:
            raise ValueError("Expected a populated Questrade Activities export.")
        for index, values in enumerate(rows[1:], 2):
            if len(values) != len(HEADERS):
                raise ValueError(f"Unexpected columns in Activities row {index}.")
            account = accounts.get(str(values[11]))
            if not account or sources.setdefault(account, digest) != digest:
                raise ValueError(
                    f"Unmapped or overlapping account in Activities row {index}."
                )
            try:
                record = _row(values)
            except (AttributeError, ValueError):
                raise ValueError(
                    f"Check dates, trade and amounts in Activities row {index}."
                ) from None
            if record[0] > f"{through}-12-31":
                raise ValueError(
                    f"Activities row {index} extends beyond the approved close."
                )
            # A source row, not a trade signature, identifies each identical fill.
            batch.append((digest, index, account, *record))
    if not batch:
        raise ValueError("Missing Activities exports.")
    batch.sort()
    select = "SELECT * FROM export_activity ORDER BY digest,source_row"
    if not db.scalar(text("SELECT count(*) FROM export_activity")):
        db.exec_driver_sql(
            "INSERT INTO export_activity VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch
        )
    if db.exec_driver_sql(select).all() != batch:
        raise ValueError("Activities evidence changed. Review before replacing.")
    return len(batch)


def load_activities(db: Connection):
    """Transactions use trade dates. Retain settlement separately for tax reporting."""
    rows = []
    query = text(
        "SELECT * FROM export_activity ORDER BY transaction_day DESC,digest,source_row"
    )
    for saved in db.execute(query).mappings():
        row = dict(saved)
        row["trade"] = row["activity_type"] == "Trades"
        row["day"] = date.fromisoformat(row.pop("transaction_day"))
        for key in ("quantity", "price", "gross", "commission", "net"):
            row[key] = Decimal(row[key])
        rows.append(row)
    return rows
