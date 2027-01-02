"""Keep planner accuracy and household daily history separate from annual closes."""

from alembic import op

revision = "0004_overview"
down_revision = "0003_export_activity"


def upgrade():
    op.execute("ALTER TABLE valuation ADD COLUMN accuracy TEXT")
    op.execute("ALTER TABLE reporting_account ADD COLUMN display_name TEXT")
    op.execute("""
        CREATE TABLE household_observation (
            day TEXT PRIMARY KEY,
            value_cad TEXT NOT NULL,
            high_cad TEXT NOT NULL
        )
    """)
