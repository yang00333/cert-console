"""Streaming CSV export (A6). Uses the same where/order builder as the list endpoint, so the
export preserves the current search and sort (AGENTS.md rule 7).

One SELECT is streamed with fetchmany: in WAL mode the statement reads a consistent snapshot
and does not block writers or other readers, so the list endpoint stays responsive."""
import csv
import io
from collections.abc import Iterator

from app import db
from app.queries import order_by_clause, where_clause

HEADER = ["learner_name", "course_title", "serial_number", "issue_date"]
BATCH = 2000


def _safe(value: str) -> str:
    """Neutralise spreadsheet formula injection."""
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


def prepare(tenant_id: int, q: str | None, sort: str, order: str) -> tuple[str, list]:
    """Validate sort/order before streaming starts, so a bad request is a clean 400."""
    where, params = where_clause(tenant_id, q)
    sql = (f"SELECT c.learner_name, c.course_title, c.serial, c.local_date"
           f" FROM certificates c {where} {order_by_clause(sort, order)}")
    return sql, params


def stream_csv(sql: str, params: list) -> Iterator[str]:
    # Starlette advances sync generators on threadpool threads, possibly different ones.
    conn = db.connect(check_same_thread=False)
    try:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(HEADER)
        cur = conn.execute(sql, params)
        while True:
            rows = cur.fetchmany(BATCH)
            if not rows:
                break
            for r in rows:
                writer.writerow([_safe(r[0]), _safe(r[1]), r[2], r[3]])
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate()
        if buf.tell():
            yield buf.getvalue()
    finally:
        conn.close()
