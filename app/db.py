"""SQLite access. See AGENTS.md rules 3-4: one connection per request, autocommit mode,
explicit BEGIN IMMEDIATE for every write."""
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    tz TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admins (
    id INTEGER PRIMARY KEY,
    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
    email TEXT NOT NULL UNIQUE,
    token TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY,
    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
    title TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_courses_tenant ON courses(tenant_id);
CREATE TABLE IF NOT EXISTS learners (
    id INTEGER PRIMARY KEY,
    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS enrollments (
    id INTEGER PRIMARY KEY,
    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
    course_id INTEGER NOT NULL REFERENCES courses(id),
    learner_id INTEGER NOT NULL REFERENCES learners(id),
    completed_at TEXT,
    UNIQUE (course_id, learner_id)
);
-- learner_name / course_title / local_* are copied at issue time (see README known risks).
CREATE TABLE IF NOT EXISTS certificates (
    id INTEGER PRIMARY KEY,
    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
    course_id INTEGER NOT NULL REFERENCES courses(id),
    learner_id INTEGER NOT NULL REFERENCES learners(id),
    serial TEXT NOT NULL UNIQUE,
    learner_name TEXT NOT NULL,
    course_title TEXT NOT NULL,
    issued_at_utc TEXT NOT NULL,
    local_date TEXT NOT NULL,
    local_datetime TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'REVOKED')),
    revoked_at TEXT,
    operation_id INTEGER,
    UNIQUE (tenant_id, course_id, learner_id)
);
CREATE INDEX IF NOT EXISTS idx_cert_date ON certificates(tenant_id, local_date, id);
CREATE INDEX IF NOT EXISTS idx_cert_learner ON certificates(tenant_id, learner_name, id);
CREATE INDEX IF NOT EXISTS idx_cert_course ON certificates(tenant_id, course_title, id);
CREATE INDEX IF NOT EXISTS idx_cert_serial ON certificates(tenant_id, serial);
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY,
    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
    actor_id INTEGER NOT NULL REFERENCES admins(id),
    action TEXT NOT NULL CHECK (action IN ('ISSUE', 'REVOKE')),
    certificate_id INTEGER NOT NULL REFERENCES certificates(id),
    operation_id INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE (certificate_id, action)
);
CREATE TABLE IF NOT EXISTS bulk_operations (
    id INTEGER PRIMARY KEY,
    tenant_id INTEGER NOT NULL REFERENCES tenants(id),
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    course_id INTEGER NOT NULL,
    result_json TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (tenant_id, idempotency_key)
);
"""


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


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_local(issued_at_utc: str, tz: str) -> tuple[str, str]:
    """'2026-01-10T13:30:00Z', 'Australia/Sydney' -> ('2026-01-11', '2026-01-11 00:30').
    Uses zoneinfo so DST is handled (AGENTS.md rule 8)."""
    utc = datetime.strptime(issued_at_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    local = utc.astimezone(ZoneInfo(tz))
    return local.strftime("%Y-%m-%d"), local.strftime("%Y-%m-%d %H:%M")


def init_db() -> None:
    """Create schema; seed demo data only if the DB has no tenants yet."""
    from app.seed import seed

    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM tenants").fetchone()[0] == 0:
            seed(conn)
    finally:
        conn.close()
