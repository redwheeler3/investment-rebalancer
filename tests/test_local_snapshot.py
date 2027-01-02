"""Exercise the Windows protection boundary with a disposable test account."""

import sys
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from src.dashboard import snapshot
from src.dashboard.closed_years import AccountHistory, load_history, seed_history
from src.dashboard.database import open_database


@pytest.mark.skipif(sys.platform != "win32", reason="Windows per-user storage")
def test_snapshot_round_trip_and_rejects_extra_tables(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    data = {
        "Synthetic account": AccountHistory(
            "investment",
            {2: (date(2025, 1, 1), Decimal(100))},
            {2025: (Decimal(0), Decimal(110))},
        )
    }
    engine = open_database()
    try:
        with engine.begin() as db:
            seed_history(db, data, "sample", 2025)
        snapshot.publish_snapshot(engine)
        path = snapshot.local_folder() / snapshot.SNAPSHOT
        encrypted = path.read_bytes()
        assert (
            b"SQLite format" not in encrypted and b"Synthetic account" not in encrypted
        )
        with engine.begin() as db:
            db.execute(text("CREATE TABLE sessions (token TEXT)"))
        with pytest.raises(ValueError, match="schema"):
            snapshot.publish_snapshot(engine)
        assert path.read_bytes() == encrypted
    finally:
        engine.dispose()
    restored = snapshot.read_snapshot()
    try:
        with restored.connect() as db:
            assert load_history(db) == data
    finally:
        restored.dispose()
