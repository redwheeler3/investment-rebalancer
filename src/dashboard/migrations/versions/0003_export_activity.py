"""Keep closed-year export evidence independent of API posting revisions."""

from alembic import op

revision = "0003_export_activity"
down_revision = "0002_performance"


def upgrade():
    op.execute("""
        CREATE TABLE export_activity (
            digest TEXT NOT NULL,
            source_row INTEGER NOT NULL CHECK(source_row >= 2),
            account_id INTEGER NOT NULL REFERENCES reporting_account(id),
            transaction_day TEXT NOT NULL,
            settlement_day TEXT NOT NULL,
            action TEXT NOT NULL,
            symbol TEXT NOT NULL,
            description TEXT NOT NULL,
            quantity TEXT NOT NULL,
            price TEXT NOT NULL,
            gross TEXT NOT NULL,
            commission TEXT NOT NULL,
            net TEXT NOT NULL,
            currency TEXT NOT NULL CHECK(currency IN ('CAD','USD')),
            activity_type TEXT NOT NULL,
            account_type TEXT NOT NULL,
            PRIMARY KEY(digest,source_row)
        )
    """)
