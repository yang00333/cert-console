"""Actor context: `Authorization: Bearer <token>` -> admin bound to exactly one tenant.
Demo only, not production auth (see AGENTS.md out of scope)."""
from dataclasses import dataclass

from fastapi import Header, HTTPException

from app import db


@dataclass(frozen=True)
class Actor:
    admin_id: int
    email: str
    tenant_id: int
    tenant_name: str
    tz: str


def get_actor(authorization: str | None = Header(default=None)) -> Actor:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT a.id, a.email, t.id AS tenant_id, t.name, t.tz"
            " FROM admins a JOIN tenants t ON t.id = a.tenant_id WHERE a.token = ?",
            (token,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(401, "Unknown token")
    return Actor(row["id"], row["email"], row["tenant_id"], row["name"], row["tz"])
