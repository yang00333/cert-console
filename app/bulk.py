"""Bulk issue with idempotency (A2, A3, A4).

The whole logical operation is ONE SQLite write transaction opened with BEGIN IMMEDIATE.
SQLite allows a single writer, so a concurrent request with the same key waits in the busy
handler until the first commits, then finds the completed operation and replays its stored
result. No caller can ever observe a half-done operation. A crash rolls everything back and
leaves the key unused. See AGENTS.md rules 4-6.
"""
import hashlib
import json
import os
import sqlite3
import time
import uuid

from fastapi import HTTPException

from app import db
from app.auth import Actor

# Test seam: widens the window between "key not found" and the first write, so concurrent
# tests reliably overlap inside SQLite. Without it a ~1 ms transaction never races and the
# A2 test passed even with plain BEGIN (mutation check, see ai/decision-log.md). Unset = 0.
_TEST_DELAY_S = float(os.environ.get("CERT_TEST_BULK_DELAY_MS", "0")) / 1000


class Outcome:
    ISSUED = "issued"
    SKIPPED = "skipped"
    FAILED = "failed"


def request_hash(body: dict) -> str:
    """Canonical hash of the whole payload: any difference (course or otherwise) -> 409."""
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def run_bulk_issue(actor: Actor, key: str, body: dict) -> tuple[str, bool]:
    """Returns (result_json, replayed). Raises HTTPException 404 / 409."""
    course_id = body.get("course_id")
    if not isinstance(course_id, int) or isinstance(course_id, bool):
        raise HTTPException(422, "course_id must be an integer")
    req_hash = request_hash(body)

    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            result = _locked(conn, actor, key, req_hash, course_id)
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        return result
    finally:
        conn.close()


def _locked(conn: sqlite3.Connection, actor: Actor, key: str, req_hash: str,
            course_id: int) -> tuple[str, bool]:
    """Runs inside BEGIN IMMEDIATE. Commits on success; caller rolls back on exceptions."""
    existing = conn.execute(
        "SELECT request_hash, result_json FROM bulk_operations"
        " WHERE tenant_id = ? AND idempotency_key = ?",
        (actor.tenant_id, key),
    ).fetchone()
    if existing is not None:
        if existing["request_hash"] != req_hash:
            raise HTTPException(409, "Idempotency-Key was already used with a different request")
        conn.execute("ROLLBACK")
        return existing["result_json"], True
    if _TEST_DELAY_S:
        time.sleep(_TEST_DELAY_S)

    course = conn.execute(
        "SELECT id, title FROM courses WHERE id = ? AND tenant_id = ?",
        (course_id, actor.tenant_id),
    ).fetchone()
    if course is None:  # cross-tenant or nonexistent: same 404, nothing written (A1)
        raise HTTPException(404, "Course not found")

    now = db.utc_now_iso()
    op_id = conn.execute(
        "INSERT INTO bulk_operations(tenant_id, idempotency_key, request_hash, course_id,"
        " created_at) VALUES (?, ?, ?, ?, ?)",
        (actor.tenant_id, key, req_hash, course_id, now),
    ).lastrowid

    rows = conn.execute(
        "SELECT l.id AS learner_id, l.name, e.completed_at, c.status AS cert_status"
        " FROM enrollments e"
        " JOIN learners l ON l.id = e.learner_id AND l.tenant_id = e.tenant_id"
        " LEFT JOIN certificates c ON c.tenant_id = e.tenant_id"
        "   AND c.course_id = e.course_id AND c.learner_id = e.learner_id"
        " WHERE e.tenant_id = ? AND e.course_id = ?"
        " ORDER BY l.name, l.id",
        (actor.tenant_id, course_id),
    ).fetchall()

    local_date, local_dt = db.to_local(now, actor.tz)
    prefix = actor.tenant_name[:1].upper()
    outcomes = []
    for r in rows:
        base = {"learner_id": r["learner_id"], "learner_name": r["name"]}
        if r["completed_at"] is None:
            outcomes.append({**base, "outcome": Outcome.SKIPPED, "reason": "incomplete"})
            continue
        if r["cert_status"] is not None:
            reason = "already_certified" if r["cert_status"] == "ACTIVE" else "revoked"
            outcomes.append({**base, "outcome": Outcome.SKIPPED, "reason": reason})
            continue
        conn.execute("SAVEPOINT learner")
        try:
            serial = f"{prefix}-{uuid.uuid4().hex[:12].upper()}"
            cert_id = conn.execute(
                "INSERT INTO certificates(tenant_id, course_id, learner_id, serial,"
                " learner_name, course_title, issued_at_utc, local_date, local_datetime,"
                " operation_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (actor.tenant_id, course_id, r["learner_id"], serial, r["name"],
                 course["title"], now, local_date, local_dt, op_id),
            ).lastrowid
            conn.execute(
                "INSERT INTO audit_events(tenant_id, actor_id, action, certificate_id,"
                " operation_id, created_at) VALUES (?, ?, 'ISSUE', ?, ?, ?)",
                (actor.tenant_id, actor.admin_id, cert_id, op_id, now),
            )
            conn.execute("RELEASE learner")
            outcomes.append({**base, "outcome": Outcome.ISSUED, "certificate_id": cert_id,
                             "serial": serial})
        except sqlite3.Error as exc:
            conn.execute("ROLLBACK TO learner")
            conn.execute("RELEASE learner")
            outcomes.append({**base, "outcome": Outcome.FAILED, "reason": str(exc)})

    summary = {k: sum(o["outcome"] == k for o in outcomes)
               for k in (Outcome.ISSUED, Outcome.SKIPPED, Outcome.FAILED)}
    result_json = json.dumps({
        "operation_id": op_id,
        "idempotency_key": key,
        "course_id": course_id,
        "course_title": course["title"],
        "created_at": now,
        "summary": summary,
        "outcomes": outcomes,
    })
    conn.execute("UPDATE bulk_operations SET result_json = ? WHERE id = ?", (result_json, op_id))
    conn.execute("COMMIT")
    return result_json, False
