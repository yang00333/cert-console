"""Generate N certificates for one tenant (A6). Does not touch the quick-start seed: it only
adds rows (initialising + seeding the DB first if it does not exist yet).

    .venv/bin/python scripts/gen_certs.py --tenant East --count 100000 [--db PATH]

Deliberate ties for the stability checks:
  learner_name  200 distinct names ("Gen Learner 000".."199") -> ~500 rows each
  course_title  10 distinct titles                            -> ~10,000 rows each
  issue_date    ~90 local days, crossing Sydney's DST start   -> ~1,100 rows each
Each run uses a random batch token, so serials stay unique if you run it twice.
"""
import argparse
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

N_COURSES = 10
N_NAMES = 200


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="East")
    ap.add_argument("--count", type=int, default=100_000)
    ap.add_argument("--db", help="DB path (default: $CERT_DB or data/app.db)")
    args = ap.parse_args()
    if args.db:
        os.environ["CERT_DB"] = args.db

    from app import db

    db.init_db()
    conn = db.connect()
    t0 = time.monotonic()
    tenant = conn.execute("SELECT id, name, tz FROM tenants WHERE name = ?", (args.tenant,)).fetchone()
    if tenant is None:
        sys.exit(f"unknown tenant {args.tenant!r}")
    tid, tz = tenant["id"], tenant["tz"]
    admin_id = conn.execute("SELECT id FROM admins WHERE tenant_id = ?", (tid,)).fetchone()[0]
    batch = uuid.uuid4().hex[:6].upper()
    prefix = f"{tenant['name'][:1].upper()}-GEN{batch}"
    per_course = -(-args.count // N_COURSES)  # learners needed (ceil)
    base = datetime(2025, 9, 1, tzinfo=timezone.utc)  # 90 days, crosses DST start (5 Oct 2025)

    conn.execute("BEGIN IMMEDIATE")
    try:
        course_ids = [conn.execute("INSERT INTO courses(tenant_id, title) VALUES (?, ?)",
                                   (tid, f"Gen Course {batch} {c:02d}")).lastrowid
                      for c in range(N_COURSES)]
        titles = {cid: f"Gen Course {batch} {c:02d}" for c, cid in enumerate(course_ids)}
        first_learner = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM learners").fetchone()[0]
        conn.executemany(
            "INSERT INTO learners(id, tenant_id, name) VALUES (?, ?, ?)",
            ((first_learner + i, tid, f"Gen Learner {i % N_NAMES:03d}") for i in range(per_course)),
        )
        first_cert = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM certificates").fetchone()[0]
        certs, enrollments, audits = [], [], []
        for i in range(args.count):
            course_id = course_ids[i % N_COURSES]
            learner_id = first_learner + i // N_COURSES
            issued = (base + timedelta(minutes=(i * 7919) % (90 * 24 * 60))).strftime("%Y-%m-%dT%H:%M:%SZ")
            local_date, local_dt = db.to_local(issued, tz)
            cert_id = first_cert + i
            certs.append((cert_id, tid, course_id, learner_id, f"{prefix}-{i:06d}",
                          f"Gen Learner {(i // N_COURSES) % N_NAMES:03d}", titles[course_id],
                          issued, local_date, local_dt))
            enrollments.append((tid, course_id, learner_id, issued))
            audits.append((tid, admin_id, cert_id, issued))
        conn.executemany(
            "INSERT INTO enrollments(tenant_id, course_id, learner_id, completed_at) VALUES (?, ?, ?, ?)",
            enrollments)
        conn.executemany(
            "INSERT INTO certificates(id, tenant_id, course_id, learner_id, serial, learner_name,"
            " course_title, issued_at_utc, local_date, local_datetime) VALUES (?,?,?,?,?,?,?,?,?,?)",
            certs)
        conn.executemany(
            "INSERT INTO audit_events(tenant_id, actor_id, action, certificate_id, created_at)"
            " VALUES (?, ?, 'ISSUE', ?, ?)", audits)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    print(f"Inserted {args.count} certificates for {args.tenant} (batch {batch}) "
          f"into {db.db_path()} in {time.monotonic() - t0:.1f}s")


if __name__ == "__main__":
    main()
