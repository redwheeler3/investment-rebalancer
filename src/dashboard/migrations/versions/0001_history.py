"""Preserve source observations separately from accepted broker-day revisions."""

from alembic import op

revision = "0001_history"
down_revision = None


def upgrade():
    # Broker numbers can start with zero. Only internal IDs join the tables.
    op.execute("""
        CREATE TABLE broker_account (
            id INTEGER PRIMARY KEY,
            number TEXT NOT NULL UNIQUE CHECK(length(number) > 0)
        )
    """)
    op.execute("""
        CREATE TABLE activity_read (
            id INTEGER PRIMARY KEY,
            account_id INTEGER NOT NULL REFERENCES broker_account(id),
            observed_at TEXT NOT NULL,
            start_at TEXT NOT NULL,
            end_at TEXT NOT NULL,
            status TEXT NOT NULL
        )
    """)
    op.execute("""
        CREATE TABLE day_revision (
            id INTEGER PRIMARY KEY,
            read_id INTEGER NOT NULL REFERENCES activity_read(id),
            broker_day TEXT NOT NULL,
            disputed INTEGER NOT NULL CHECK(disputed IN (0,1)),
            UNIQUE(read_id, broker_day)
        )
    """)
    # Ordinal preserves identical fills. Decimal strings avoid a second rounding
    # step through SQLite REAL. Monetary arithmetic belongs in Python Decimal.
    op.execute("""
        CREATE TABLE activity (
            revision_id INTEGER NOT NULL REFERENCES day_revision(id),
            ordinal INTEGER NOT NULL,
            posted_at TEXT NOT NULL,
            trade_at TEXT NOT NULL,
            settlement_at TEXT NOT NULL,
            type TEXT NOT NULL,
            action TEXT NOT NULL,
            symbol TEXT NOT NULL,
            symbol_id TEXT NOT NULL,
            description TEXT NOT NULL,
            currency TEXT NOT NULL,
            quantity TEXT NOT NULL,
            price TEXT NOT NULL,
            gross TEXT NOT NULL,
            commission TEXT NOT NULL,
            net TEXT NOT NULL,
            PRIMARY KEY(revision_id, ordinal)
        )
    """)
    # A disputed day can have zero rows. Choose its last accepted revision
    # before joining activity, preserving both the prior rows and the warning.
    op.execute("""
        CREATE VIEW current_activity AS
        WITH latest AS (
            SELECT r.account_id, d.broker_day, max(d.id) AS newest,
                   max(CASE WHEN d.disputed = 0 THEN d.id END) AS accepted
            FROM day_revision d JOIN activity_read r ON r.id = d.read_id
            GROUP BY r.account_id, d.broker_day
        )
        SELECT l.account_id, l.broker_day, l.newest <> l.accepted AS disputed, a.*
        FROM latest l JOIN activity a ON a.revision_id = l.accepted
    """)
    op.execute("""
        CREATE TABLE valuation (
            id INTEGER PRIMARY KEY,
            observed_at TEXT NOT NULL,
            reporting_day TEXT NOT NULL,
            total_cad TEXT NOT NULL,
            usd_to_cad TEXT NOT NULL,
            external_json TEXT NOT NULL,
            transfers_json TEXT NOT NULL,
            rules_json TEXT NOT NULL
        )
    """)
    op.execute("""
        CREATE TABLE account_valuation (
            valuation_id INTEGER NOT NULL REFERENCES valuation(id),
            account_id INTEGER NOT NULL REFERENCES broker_account(id),
            account_type TEXT NOT NULL,
            registration TEXT NOT NULL,
            cash_observed_at TEXT NOT NULL,
            cash_cad TEXT NOT NULL,
            cash_usd TEXT NOT NULL,
            value_cad TEXT NOT NULL,
            positions_json TEXT NOT NULL,
            PRIMARY KEY(valuation_id, account_id)
        )
    """)
    op.execute("""
        CREATE TABLE journal_checkpoint (
            id INTEGER PRIMARY KEY CHECK(id = 1),
            line_count INTEGER NOT NULL,
            prefix_digest TEXT NOT NULL
        )
    """)
