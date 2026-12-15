# AGENTS.md — Certificate Admin Console

## Stack
- Python 3.11+, FastAPI + uvicorn, stdlib sqlite3 (WAL), zoneinfo (+ tzdata pkg).
- Frontend: Vue 3 global build vendored in static/vendor/, single static/index.html. No Node, no build step.
- Layout: app/ (main.py, db.py, auth.py, queries.py, bulk.py, export.py), scripts/, tests/, static/.

## Commands
- Start (installs deps into .venv, seeds demo DB if absent, serves UI+API on :8000): `python3 start.py`
- Reset demo data: `python3 start.py --reset`
- Verify (spawns a real uvicorn on a temp DB + free port): `.venv/bin/python -m pytest -q`
- 100k rows: `.venv/bin/python scripts/gen_certs.py --tenant East --count 100000 [--db PATH]`

## Rules that must never break
1. Every query on tenant data has `tenant_id = ?` bound from the authenticated actor, never from the request.
2. Cross-tenant ids return 404 (same body as nonexistent). Never 403, never partial data.
3. Endpoint handlers are plain `def` (sync). Open a sqlite3 connection inside the handler/generator; never share one across requests.
4. Connections: `isolation_level=None`, `PRAGMA journal_mode=WAL`, `busy_timeout=30000`. Every write starts with `BEGIN IMMEDIATE`.
5. Bulk issue: idempotency record + all certificates + audit events + stored result commit in ONE transaction.
6. Audit: exactly one ISSUE per issued certificate, one REVOKE per revocation. Enforced by UNIQUE(certificate_id, action).
7. List and export use the SAME query builder; every ORDER BY ends with `, c.id <dir>`. Sort fields are whitelisted.
   Tests must assert the tiebreaker explicitly and cover DESC sorts on heavily tied fields: comparing two exports
   alone cannot catch a missing tiebreaker, because SQLite returns ties in id order by accident.
8. Local dates come from zoneinfo with the tenant's IANA zone. Never fixed offsets, never the server's local time.
9. LIKE search escapes % and _ (ESCAPE '\').
10. Concurrency and export tests hit a real server over HTTP, never TestClient.

## How to work
- Smallest vertical slice first; commit after each green step with a message naming the acceptance ID (A1–A7).
- Before claiming done: run pytest and paste the real output. If a test fails, say so; do not weaken the test.
- Mutation checks, one run each: A2 with plain `BEGIN` instead of `BEGIN IMMEDIATE`, A6 with the id tiebreaker
  removed. Confirm the test fails, restore, confirm it passes. Record the result in ai/decision-log.md.
- Do not add dependencies beyond requirements.txt without asking.
- Prefer boring SQL over abstractions. No ORM.
- When unsure about a requirement, quote the brief line and ask; do not invent behavior.
- Keep ai/ files intact; never rewrite history.

## Out of scope
- Login UI, real auth, cloud deploy, notifications, Docker, i18n, visual polish.
- Background job queues (bulk issue is synchronous and small).
- written-answers.md: candidate-only, no AI help of any kind.
