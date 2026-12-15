from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import db
from app.auth import Actor, get_actor
from app import export
from app.bulk import run_bulk_issue
from app.queries import LIST_COLUMNS, order_by_clause, where_clause

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
NOT_FOUND = "Certificate not found"  # identical for nonexistent and cross-tenant (rule 2)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="Certificate Admin Console", lifespan=lifespan)


@app.get("/api/health")
def health() -> dict:
    conn = db.connect()
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()
    return {"ok": True, "journal_mode": mode}


@app.get("/api/actors")
def list_actors() -> list[dict]:
    """Demo-only actor picker for the UI (no login UI per brief)."""
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT a.email, a.token, t.name AS tenant, t.tz FROM admins a"
            " JOIN tenants t ON t.id = a.tenant_id ORDER BY a.id"
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


@app.get("/api/me")
def me(actor: Actor = Depends(get_actor)) -> dict:
    return {"email": actor.email, "tenant": actor.tenant_name, "tz": actor.tz}


@app.get("/api/courses")
def list_courses(actor: Actor = Depends(get_actor)) -> list[dict]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, title FROM courses WHERE tenant_id = ? ORDER BY title, id",
            (actor.tenant_id,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


@app.get("/api/certificates")
def list_certificates(
    q: str | None = None,
    sort: str = "issue_date",
    order: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    actor: Actor = Depends(get_actor),
) -> dict:
    where, params = where_clause(actor.tenant_id, q)
    order_sql = order_by_clause(sort, order)
    conn = db.connect()
    try:
        total = conn.execute(f"SELECT COUNT(*) FROM certificates c {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT {LIST_COLUMNS} FROM certificates c {where} {order_sql} LIMIT ? OFFSET ?",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
    finally:
        conn.close()
    return {"items": [dict(r) for r in rows], "total": total, "page": page, "page_size": page_size}


@app.get("/api/certificates/export.csv")
def export_csv(
    q: str | None = None,
    sort: str = "issue_date",
    order: str = "desc",
    actor: Actor = Depends(get_actor),
) -> StreamingResponse:
    """Declared before /api/certificates/{cert_id} so 'export.csv' is not parsed as an id."""
    sql, params = export.prepare(actor.tenant_id, q, sort, order)
    return StreamingResponse(
        export.stream_csv(sql, params),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="certificates.csv"'},
    )


def _load_detail(conn, actor: Actor, cert_id: int) -> dict | None:
    row = conn.execute(
        "SELECT c.id, c.serial, c.learner_name, c.course_title, c.issued_at_utc,"
        " c.local_date AS issue_date, c.local_datetime AS issued_at_local, c.status,"
        " c.revoked_at FROM certificates c WHERE c.id = ? AND c.tenant_id = ?",
        (cert_id, actor.tenant_id),
    ).fetchone()
    if row is None:
        return None
    audit = conn.execute(
        "SELECT e.id, e.action, e.created_at, a.email AS actor FROM audit_events e"
        " JOIN admins a ON a.id = e.actor_id"
        " WHERE e.certificate_id = ? AND e.tenant_id = ? ORDER BY e.id",
        (cert_id, actor.tenant_id),
    ).fetchall()
    return {**dict(row), "tz": actor.tz, "audit": [dict(e) for e in audit]}


@app.get("/api/certificates/{cert_id}")
def get_certificate(cert_id: int, actor: Actor = Depends(get_actor)) -> dict:
    conn = db.connect()
    try:
        detail = _load_detail(conn, actor, cert_id)
    finally:
        conn.close()
    if detail is None:
        raise HTTPException(404, NOT_FOUND)
    return detail


@app.post("/api/certificates/{cert_id}/revoke")
def revoke_certificate(cert_id: int, actor: Actor = Depends(get_actor)) -> dict:
    """Idempotent (A7): only the ACTIVE -> REVOKED transition writes an audit event.
    The conditional UPDATE runs under BEGIN IMMEDIATE, so concurrent callers serialise and
    exactly one sees rowcount == 1."""
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            now = db.utc_now_iso()
            cur = conn.execute(
                "UPDATE certificates SET status = 'REVOKED', revoked_at = ?"
                " WHERE id = ? AND tenant_id = ? AND status = 'ACTIVE'",
                (now, cert_id, actor.tenant_id),
            )
            changed = cur.rowcount == 1
            if changed:
                conn.execute(
                    "INSERT INTO audit_events(tenant_id, actor_id, action, certificate_id,"
                    " created_at) VALUES (?, ?, 'REVOKE', ?, ?)",
                    (actor.tenant_id, actor.admin_id, cert_id, now),
                )
            detail = _load_detail(conn, actor, cert_id)
            if detail is None:
                conn.execute("ROLLBACK")
                raise HTTPException(404, NOT_FOUND)
            conn.execute("COMMIT")
        except HTTPException:
            raise
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return {**detail, "changed": changed}


@app.post("/api/bulk-issue")
def bulk_issue(
    body: dict = Body(...),
    idempotency_key: str | None = Header(default=None),
    actor: Actor = Depends(get_actor),
) -> Response:
    """Issue certificates for a course to all eligible learners. Same Idempotency-Key +
    same body -> the stored result of the one logical operation (A2); different body -> 409
    (A3). Replays carry `Idempotent-Replayed: true`."""
    key = (idempotency_key or "").strip()
    if not key or len(key) > 200:
        raise HTTPException(400, "Idempotency-Key header is required (1-200 chars)")
    result_json, replayed = run_bulk_issue(actor, key, body)
    headers = {"Idempotent-Replayed": "true"} if replayed else {}
    return Response(content=result_json, media_type="application/json", headers=headers)


# Mounted last so /api routes take precedence.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
