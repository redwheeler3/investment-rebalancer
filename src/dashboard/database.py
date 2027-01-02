"""Open a SQLite database and apply the dashboard schema on the same connection."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Engine, create_engine, event


def open_database(path: Path | None = None, *, image: bytes | None = None) -> Engine:
    """Use memory for rehearsals. Persistent copies belong on private storage."""
    if path is not None and image is not None:
        raise ValueError("Snapshots may only be opened in memory.")
    url = URL.create("sqlite", database=str(path.resolve()) if path else ":memory:")
    engine = create_engine(url, hide_parameters=True)

    @event.listens_for(engine, "connect")
    def configure(db, _):
        # Let SQLAlchemy start transactions explicitly, including schema changes.
        db.isolation_level = None
        if image is not None:
            db.deserialize(image)
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA temp_store = MEMORY")

    @event.listens_for(engine, "begin")
    def begin(connection):
        connection.exec_driver_sql("BEGIN")

    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).with_name("migrations"))
    )
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    except Exception:
        engine.dispose()
        raise
    return engine
