"""SQLite access. See AGENTS.md rules 3-4: one connection per request, autocommit mode,
explicit BEGIN IMMEDIATE for every write."""
import os
import sqlite3
from pathlib import Path


def db_path() -> Path:
    return Path(os.environ.get("CERT_DB", "data/app.db"))


def connect(check_same_thread: bool = True) -> sqlite3.Connection:
    """Open a new connection. Pass check_same_thread=False only for streaming generators,
    which Starlette may advance on different threadpool threads."""
    conn = sqlite3.connect(
        db_path(), isolation_level=None, timeout=30, check_same_thread=check_same_thread
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    """Create the DB file if absent. Schema and seed data arrive in step 2."""
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    conn.close()
