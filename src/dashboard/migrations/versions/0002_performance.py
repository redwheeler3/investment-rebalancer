"""Keep verified historical performance separate from broker observations."""

from alembic import op

revision = "0002_performance"
down_revision = "0001_history"


def upgrade():
    op.execute("""
        CREATE TABLE performance_source (
            id INTEGER PRIMARY KEY CHECK(id = 1),
            digest TEXT NOT NULL,
            through_year INTEGER NOT NULL
        )
    """)
    # An investment account may span more than one broker. Only confirmed
    # mappings can connect it to current activity after the historical close.
    op.execute("""
        CREATE TABLE reporting_account (
            id INTEGER PRIMARY KEY,
            label TEXT UNIQUE NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('investment', 'savings', 'insurance')),
            broker_id INTEGER UNIQUE REFERENCES broker_account(id),
            savings_key TEXT UNIQUE,
            CHECK(broker_id IS NULL OR kind = 'investment'),
            CHECK(savings_key IS NULL OR kind = 'savings')
        )
    """)
    op.execute("""
        CREATE TABLE historical_flow (
            account_id INTEGER NOT NULL REFERENCES reporting_account(id),
            source_row INTEGER NOT NULL CHECK(source_row > 0),
            effective_day TEXT NOT NULL,
            amount_cad TEXT NOT NULL,
            PRIMARY KEY(account_id, source_row)
        )
    """)
    op.execute("""
        CREATE TABLE historical_balance (
            account_id INTEGER NOT NULL REFERENCES reporting_account(id),
            year INTEGER NOT NULL,
            opening_cad TEXT NOT NULL,
            closing_cad TEXT NOT NULL,
            PRIMARY KEY(account_id, year)
        )
    """)
    op.execute("""
        CREATE TABLE closing_evidence (
            account_id INTEGER NOT NULL,
            year INTEGER NOT NULL,
            as_of TEXT NOT NULL,
            digest TEXT NOT NULL,
            source_row INTEGER NOT NULL CHECK(source_row > 0),
            value_cad TEXT NOT NULL,
            PRIMARY KEY(account_id, year),
            FOREIGN KEY(account_id,year) REFERENCES historical_balance(account_id,year)
        )
    """)
