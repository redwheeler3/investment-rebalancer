"""Replay the private scheduled journal into a dashboard database.

Run python -m src.dashboard.import_history for a read-only rehearsal. The
CLI always uses memory and prints counts only. It has no broker connection.
"""

import json
from dataclasses import dataclass
from datetime import UTC, date
from decimal import Decimal
from hashlib import sha256

from sqlalchemy import Connection, Engine, text

from src.activity_history import (
    ActivityHistory,
    broker_timestamp,
    normalize_activity,
    verify_valuation,
)
from src.broker_cash import BROKER_ZONE
from src.dashboard.database import open_database
from src.paths import get_data_dir


@dataclass(frozen=True)
class ImportResult:
    added: int
    accounts: int
    reads: int
    activities: int
    disputed_days: int
    valuations: int


def _json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _utc(stamp):
    return broker_timestamp(stamp).astimezone(UTC).isoformat()


def import_daily(db: Connection, observations) -> int:
    """Verify a read-only copy of household marks, independent of year-end history."""
    rows = []
    for item in observations:
        day = date.fromisoformat(item["date"])
        value, high = (Decimal(str(item[k])) for k in ("value", "high"))
        if not value.is_finite() or not high.is_finite() or high < value:
            raise ValueError("Invalid household observation.")
        rows.append((day.isoformat(), str(value), str(high)))
    rows.sort()
    if rows and not db.scalar(text("SELECT count(*) FROM household_observation")):
        db.exec_driver_sql("INSERT INTO household_observation VALUES(?,?,?)", rows)
    if (
        db.exec_driver_sql("SELECT * FROM household_observation ORDER BY day").all()
        != rows
    ):
        raise ValueError("Household history changed during verification.")
    return len(rows)


def _import_read(db, event, accounts):
    number = event["account"]
    if number not in accounts:
        accounts[number] = db.execute(
            text("INSERT INTO broker_account(number) VALUES (:number)"),
            {"number": number},
        ).lastrowid
    start, end = broker_timestamp(event["start"]), broker_timestamp(event["end"])
    if not start <= end <= broker_timestamp(event["as_of"]):
        raise ValueError("Invalid broker activity interval.")
    read_id = db.execute(
        text("""
        INSERT INTO activity_read(account_id, observed_at, start_at, end_at, status)
        VALUES (:id, :observed, :start, :end, :status)
    """),
        {
            "id": accounts[number],
            "observed": _utc(event["as_of"]),
            "start": _utc(event["start"]),
            "end": _utc(event["end"]),
            "status": event["status"],
        },
    ).lastrowid
    if event["status"] != "ok":
        return
    for key in ("changes", "disputed"):
        for day, rows in event[key].items():
            when = date.fromisoformat(day)
            if not start.date() <= when <= end.date():
                raise ValueError("Activity day outside its read.")
            revision = db.execute(
                text("""
                INSERT INTO day_revision(read_id, broker_day, disputed)
                VALUES (:id, :day, :disputed)
            """),
                {"id": read_id, "day": day, "disputed": key == "disputed"},
            ).lastrowid
            for ordinal, row in enumerate(rows):
                item = normalize_activity(row)
                posted = broker_timestamp(item["transactionDate"])
                if (
                    posted.astimezone(BROKER_ZONE).date() != when
                    or not start <= posted <= end
                ):
                    raise ValueError("Posting does not match its broker day.")
                db.execute(
                    text("""
                    INSERT INTO activity(revision_id, ordinal, posted_at, trade_at,
                        settlement_at, type, action, symbol, symbol_id, description,
                        currency, quantity, price, gross, commission, net)
                    VALUES (:revision, :ordinal, :transactionDate, :tradeDate,
                        :settlementDate, :type, :action, :symbol, :symbolId, :description,
                        :currency, :quantity, :price, :grossAmount, :commission, :netAmount)
                """),
                    {
                        **item,
                        "symbolId": str(item["symbolId"]),
                        "revision": revision,
                        "ordinal": ordinal,
                    },
                )


def _import_valuation(db, event, accounts):
    verify_valuation(event)
    if event["accounts"].keys() != accounts.keys():
        raise ValueError("Unmatched accounts in valuation.")
    snapshot = db.execute(
        text("""
        INSERT INTO valuation(observed_at, reporting_day, total_cad, usd_to_cad,
            external_json, transfers_json, rules_json, accuracy)
        VALUES (:stamp,:day,:total,:fx,:external,:transfers,:rules,:accuracy)
    """),
        {
            "stamp": _utc(event["as_of"]),
            "day": event["date"],
            "total": str(event["total_cad"]),
            "fx": str(event["usd_to_cad"]),
            "external": _json(event["external"]),
            "transfers": _json(event["transfers"]),
            "rules": _json(event["rules"]),
            "accuracy": event.get("accuracy"),
        },
    ).lastrowid
    for number, account in event["accounts"].items():
        db.execute(
            text("""
            INSERT INTO account_valuation(valuation_id, account_id, account_type,
                registration, cash_observed_at, cash_cad, cash_usd, value_cad, positions_json)
            VALUES (:snapshot,:account,:type,:registration,:stamp,:cad,:usd,:value,:positions)
        """),
            {
                "snapshot": snapshot,
                "account": accounts[number],
                "type": account["type"],
                "registration": account["registration"],
                "stamp": _utc(account["cash_observed_at"]),
                "cad": str(account["cash_cad"]),
                "usd": str(account["cash_usd"]),
                "value": str(account["value_cad"]),
                "positions": _json(account["positions"]),
            },
        )


def _replay(db: Connection, journal: ActivityHistory) -> int:
    """Accept only an extension of the exact previously committed journal."""
    checkpoint = db.execute(
        text("SELECT line_count, prefix_digest FROM journal_checkpoint")
    ).first()
    previous = checkpoint.line_count if checkpoint else 0
    accounts = {
        number: key
        for key, number in db.execute(text("SELECT id,number FROM broker_account"))
    }
    digest = sha256()
    count = 0
    for count, event in enumerate(journal.events(), start=1):
        digest.update((_json(event) + "\n").encode())
        if count <= previous:
            if count == previous and digest.hexdigest() != checkpoint.prefix_digest:
                raise ValueError("Previously imported history changed.")
            continue
        if event["kind"] == "activity":
            _import_read(db, event, accounts)
        elif event["kind"] == "valuation":
            _import_valuation(db, event, accounts)
        else:
            raise ValueError("Unknown journal record.")
    if count < previous:
        raise ValueError("Journal is shorter than the saved checkpoint.")
    if count > previous:
        db.execute(
            text("""
            INSERT INTO journal_checkpoint VALUES (1,:count,:digest)
            ON CONFLICT(id) DO UPDATE SET line_count=excluded.line_count,
                prefix_digest=excluded.prefix_digest
        """),
            {"count": count, "digest": digest.hexdigest()},
        )
    return count - previous


def _verify_activity(db, journal):
    """Compare every accepted posting in source order, including repeated fills."""
    result = db.execute(
        text("""
        SELECT b.number, a.broker_day, a.ordinal, a.disputed, a.posted_at,
               a.trade_at, a.settlement_at, a.type, a.action, a.symbol, a.symbol_id,
               a.description, a.currency, a.quantity, a.price, a.gross, a.commission, a.net
        FROM current_activity a JOIN broker_account b ON a.account_id=b.id
        ORDER BY b.number, a.broker_day, a.ordinal
    """)
    )
    count = 0
    for number, days in sorted(journal.days.items()):
        for day, rows in sorted(days.items()):
            for ordinal, row in enumerate(rows):
                expected = (
                    number,
                    day.isoformat(),
                    ordinal,
                    (number, day) in journal.conflicts,
                    row["transactionDate"],
                    row["tradeDate"],
                    row["settlementDate"],
                    row["type"],
                    row["action"],
                    row["symbol"],
                    str(row["symbolId"]),
                    row["description"],
                    row["currency"],
                    row["quantity"],
                    row["price"],
                    row["grossAmount"],
                    row["commission"],
                    row["netAmount"],
                )
                if result.fetchone() != expected:
                    raise ValueError(
                        "Imported activity does not reconcile to the journal."
                    )
                count += 1
    if result.fetchone() is not None:
        raise ValueError("Unexpected additional activity in the database.")
    return count


def import_history(engine: Engine, journal: ActivityHistory) -> ImportResult:
    """Advance the checkpoint only if the accepted rows agree per account and day."""
    with engine.begin() as db:
        added = _replay(db, journal)
        return ImportResult(
            added,
            db.scalar(text("SELECT count(*) FROM broker_account")),
            db.scalar(text("SELECT count(*) FROM activity_read")),
            _verify_activity(db, journal),
            len(journal.conflicts),
            db.scalar(text("SELECT count(*) FROM valuation")),
        )


def main():
    """Exercise a fresh migration, import and repeat without writing private data."""
    path = get_data_dir() / "dashboard_history.jsonl"
    if not path.is_file():
        raise SystemExit("No dashboard history journal found.")
    engine = open_database()
    try:
        journal = ActivityHistory(path)
        result = import_history(engine, journal)
        if import_history(engine, journal).added:
            raise RuntimeError("Repeated import added observations.")
        print("Verified in memory:", result)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
