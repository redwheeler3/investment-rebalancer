"""Windows-only storage for the private, read-only dashboard rehearsal.

The converter builds a fresh in-memory SQLite database from approved financial
sources. Only the encrypted image is written to disk, outside both repositories.
"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import Engine, inspect, text

from src.dashboard.database import open_database

SNAPSHOT = "performance.sqlite.dpapi"


def local_folder() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "investment-rebalancer"


def _decrypt(payload: bytes) -> bytes:
    import win32crypt

    return win32crypt.CryptUnprotectData(payload, None, None, None, 1)[1]


def read_snapshot() -> Engine:
    """Load this user's protected snapshot in memory without the source workbooks."""
    path = local_folder() / SNAPSHOT
    if not path.is_file():
        raise RuntimeError("Prepare a verified local snapshot before starting.")
    return open_database(image=_decrypt(path.read_bytes()))


def publish_snapshot(engine: Engine) -> None:
    """Publish only a freshly converted database, never a live server backup."""
    import win32crypt

    # Reject added tables, including any user/session data, before copying.
    with engine.connect() as db:
        allowed = {
            "alembic_version",
            "broker_account",
            "activity_read",
            "day_revision",
            "activity",
            "valuation",
            "account_valuation",
            "journal_checkpoint",
            "performance_source",
            "reporting_account",
            "historical_flow",
            "historical_balance",
            "closing_evidence",
            "export_activity",
            "household_observation",
        }
        if set(inspect(db).get_table_names()) != allowed:
            raise ValueError("Unexpected conversion schema.")
        if not db.scalar(text("SELECT count(*) FROM performance_source")):
            raise ValueError("Missing verified performance history.")
        image = db.connection.driver_connection.serialize()
    payload = win32crypt.CryptProtectData(
        image, "Household investments", None, None, None, 1
    )
    folder = local_folder()
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as stage:
        temporary = Path(stage) / SNAPSHOT
        with temporary.open("xb") as out:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        if _decrypt(temporary.read_bytes()) != image:
            raise ValueError("Snapshot verification failed.")
        temporary.replace(folder / SNAPSHOT)
