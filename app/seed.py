"""Quick-start demo data. The 100k generator (scripts/gen_certs.py) is separate and never
runs here.

Per tenant (East = Australia/Sydney, West = Australia/Perth), identical shapes:
  Safety 101:     Alex Lee completed (eligible), Sam Park completed (eligible),
                  Jordan Wu incomplete, Casey Kim completed + already certified
  First Aid 201:  Alex Lee + Riley Chen completed + already certified

Certificate timestamps (A5):
  Alex Lee / First Aid 201   2026-01-11T12:00:00Z  inserted first (lower id)
  Casey Kim / Safety 101     2026-01-10T13:30:00Z  East local 2026-01-11 00:30, West 2026-01-10 21:30
  Riley Chen / First Aid 201 2026-02-01T02:00:00Z
In East, Alex's and Casey's certificates share local date 2026-01-11 although their UTC dates
differ, so an ascending issue_date sort lists Alex (lower id) before Casey. Sorting by UTC date
would put Casey first.
"""
import sqlite3

from app.db import to_local

TENANTS = [
    ("East", "Australia/Sydney", "alice@east.test", "alice-token", "E"),
    ("West", "Australia/Perth", "bob@west.test", "bob-token", "W"),
]

CERTS = [  # (learner, course, issued_at_utc)
    ("Alex Lee", "First Aid 201", "2026-01-11T12:00:00Z"),
    ("Casey Kim", "Safety 101", "2026-01-10T13:30:00Z"),
    ("Riley Chen", "First Aid 201", "2026-02-01T02:00:00Z"),
]

ENROLLMENTS = [  # (learner, course, completed_at or None)
    ("Alex Lee", "Safety 101", "2025-12-01T00:00:00Z"),
    ("Sam Park", "Safety 101", "2025-12-02T00:00:00Z"),
    ("Jordan Wu", "Safety 101", None),
    ("Casey Kim", "Safety 101", "2026-01-05T00:00:00Z"),
    ("Alex Lee", "First Aid 201", "2026-01-05T00:00:00Z"),
    ("Riley Chen", "First Aid 201", "2026-01-20T00:00:00Z"),
]


def seed(conn: sqlite3.Connection) -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        for name, tz, email, token, prefix in TENANTS:
            tid = conn.execute("INSERT INTO tenants(name, tz) VALUES (?, ?)", (name, tz)).lastrowid
            admin_id = conn.execute(
                "INSERT INTO admins(tenant_id, email, token) VALUES (?, ?, ?)", (tid, email, token)
            ).lastrowid
            courses = {
                t: conn.execute(
                    "INSERT INTO courses(tenant_id, title) VALUES (?, ?)", (tid, t)
                ).lastrowid
                for t in ("Safety 101", "First Aid 201")
            }
            learners = {
                n: conn.execute(
                    "INSERT INTO learners(tenant_id, name) VALUES (?, ?)", (tid, n)
                ).lastrowid
                for n in ("Alex Lee", "Sam Park", "Jordan Wu", "Casey Kim", "Riley Chen")
            }
            for learner, course, completed in ENROLLMENTS:
                conn.execute(
                    "INSERT INTO enrollments(tenant_id, course_id, learner_id, completed_at)"
                    " VALUES (?, ?, ?, ?)",
                    (tid, courses[course], learners[learner], completed),
                )
            for i, (learner, course, issued) in enumerate(CERTS, start=1):
                local_date, local_dt = to_local(issued, tz)
                cid = conn.execute(
                    "INSERT INTO certificates(tenant_id, course_id, learner_id, serial,"
                    " learner_name, course_title, issued_at_utc, local_date, local_datetime)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, courses[course], learners[learner], f"{prefix}-SEED-{i:04d}",
                     learner, course, issued, local_date, local_dt),
                ).lastrowid
                conn.execute(
                    "INSERT INTO audit_events(tenant_id, actor_id, action, certificate_id,"
                    " created_at) VALUES (?, ?, 'ISSUE', ?, ?)",
                    (tid, admin_id, cid, issued),
                )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
