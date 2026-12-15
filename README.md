# Certificate Admin Console

Internal admin console for a multi-tenant training platform: review completions, bulk-issue,
revoke and export certificates. FastAPI + SQLite (WAL) backend; Vue 3 frontend as a single
`static/index.html` using a vendored Vue build (no Node, no build step).

## Quick start

Needs only Python 3.11+.

```bash
python3 start.py          # creates .venv, installs requirements, seeds demo DB if absent, serves http://127.0.0.1:8000
python3 start.py --reset  # delete data/app.db and re-seed the demo data
python3 start.py --port 8001
```

If the port is taken, `start.py` exits before touching the DB and names the PID holding it.
The server does not auto-reload: restart it after pulling new code.

Tests (each test module starts a real uvicorn server on a temp DB and a free port; no TestClient):

```bash
.venv/bin/python -m pytest -q
```

100,000 certificates for one tenant (adds to the DB; the quick-start seed is unchanged and each
run adds another batch with unique serials, so use `--reset` first for exactly 100k):

```bash
.venv/bin/python scripts/gen_certs.py --tenant East --count 100000 [--db PATH]
```

Generated rows have heavy ties for stability checks: 200 learner names (`Gen Learner 000`–`199`),
10 course titles, about 90 local dates crossing Sydney's DST start.

## Actors

No login UI. Send `Authorization: Bearer <token>`; the UI has an actor picker.

| Admin | Tenant | Time zone | Token |
|---|---|---|---|
| alice@east.test | East | Australia/Sydney | `alice-token` |
| bob@west.test | West | Australia/Perth | `bob-token` |

## Demo data

Same shape in both tenants:

- **Safety 101:** Alex Lee and Sam Park completed (eligible); Jordan Wu incomplete; Casey Kim
  completed and already certified (issued `2026-01-10T13:30:00Z`).
- **First Aid 201:** Alex Lee and Riley Chen completed and already certified.

On a fresh `--reset` the ids are: East certificates 1–3 (Alex Lee / First Aid 201, Casey Kim,
Riley Chen), West certificates 4–6; East courses Safety 101 = 1, First Aid 201 = 2; West
Safety 101 = 3, First Aid 201 = 4.

## API

| Method | Path | Notes |
|---|---|---|
| GET | `/api/actors` | demo actor list for the picker (no auth) |
| GET | `/api/me`, `/api/courses` | tenant-scoped |
| GET | `/api/certificates?q=&sort=&order=&page=&page_size=` | `sort` in `issue_date`, `learner_name`, `course_title`, `serial`; `order` in `asc`, `desc` |
| GET | `/api/certificates/{id}` | detail and audit events; 404 if not in your tenant |
| POST | `/api/certificates/{id}/revoke` | idempotent; `changed` says whether this call revoked it |
| POST | `/api/bulk-issue` | header `Idempotency-Key` (required), body `{"course_id": N}`; replays send `Idempotent-Replayed: true` |
| GET | `/api/certificates/export.csv?q=&sort=&order=` | streamed CSV: learner_name, course_title, serial_number, issue_date (tenant-local) |

## Reproducing A1–A7

Start from fresh data with `python3 start.py --reset`, then run these from a second terminal in
the order shown. Automated versions: `tests/test_a1_tenancy.py`, `test_a2_a4_bulk.py`,
`test_a5_local_dates.py`, `test_a6_export.py`, `test_a7_revoke.py`.

**A1 Tenant isolation.** Bob gets the same 404 for East certificate 2 as for a nonexistent id;
his list and export contain only `W-` serials; a cross-tenant bulk issue is 404 and writes no
certificate, audit or operation rows.

```bash
curl -s -w " %{http_code}\n" -H "Authorization: Bearer bob-token" http://127.0.0.1:8000/api/certificates/2
curl -s -w " %{http_code}\n" -H "Authorization: Bearer bob-token" http://127.0.0.1:8000/api/certificates/999999
# both: {"detail":"Certificate not found"} 404
curl -s -w " %{http_code}\n" -X POST -H "Authorization: Bearer bob-token" -H "Idempotency-Key: a1" -H "Content-Type: application/json" -d '{"course_id":1}' http://127.0.0.1:8000/api/bulk-issue
# {"detail":"Course not found"} 404
curl -s -H "Authorization: Bearer bob-token" http://127.0.0.1:8000/api/certificates/export.csv
# header + W-SEED-0001..0003 only
```

**A2 Retry safety.** Ten concurrent calls with one key all return 200 and the same
`operation_id`; exactly one actually executed (East Safety 101: 2 issued, 2 skipped).

```bash
for i in $(seq 1 10); do curl -s -w ' %{http_code}\n' -X POST -H "Authorization: Bearer alice-token" -H "Idempotency-Key: a2" -H "Content-Type: application/json" -d '{"course_id":1}' http://127.0.0.1:8000/api/bulk-issue | grep -oE '"operation_id":[0-9]+|[0-9]{3}$' | paste -sd' ' - & done; wait
curl -s -i -X POST -H "Authorization: Bearer alice-token" -H "Idempotency-Key: a2" -H "Content-Type: application/json" -d '{"course_id":1}' http://127.0.0.1:8000/api/bulk-issue
# 200, Idempotent-Replayed: true, same body; still exactly 2 new certificates and 2 ISSUE audit events
```

**A3 Key misuse.** The same key with a different course returns 409, and the first result is
unchanged (replaying the original request still returns it).

```bash
curl -s -w " %{http_code}\n" -X POST -H "Authorization: Bearer alice-token" -H "Idempotency-Key: a2" -H "Content-Type: application/json" -d '{"course_id":2}' http://127.0.0.1:8000/api/bulk-issue
# {"detail":"Idempotency-Key was already used with a different request"} 409
```

**A4 Learner outcomes** (West, untouched by A2):

```bash
curl -s -X POST -H "Authorization: Bearer bob-token" -H "Idempotency-Key: a4" -H "Content-Type: application/json" -d '{"course_id":3}' http://127.0.0.1:8000/api/bulk-issue
# Alex Lee issued, Sam Park issued, Jordan Wu skipped "incomplete", Casey Kim skipped "already_certified"
```

**A5 Local dates.** The same UTC instant `2026-01-10T13:30:00Z` shows East `2026-01-11 00:30` and
West `2026-01-10 21:30`. Sorting and CSV use the local date: in East, Alex Lee (UTC 2026-01-11)
and Casey Kim (UTC 2026-01-10) share local date 2026-01-11, so the ascending sort lists Alex
(lower id) first.

```bash
curl -s -H "Authorization: Bearer alice-token" "http://127.0.0.1:8000/api/certificates?q=Casey"
curl -s -H "Authorization: Bearer bob-token" "http://127.0.0.1:8000/api/certificates?q=Casey"
curl -s -H "Authorization: Bearer alice-token" "http://127.0.0.1:8000/api/certificates?sort=issue_date&order=asc"
```

**A6 Export growth.** Generate 100k rows, then export with a search and a sort twice
(50,001 lines each in well under 1 s locally, byte-identical), and request the list during a full export.

```bash
.venv/bin/python scripts/gen_certs.py --tenant East --count 100000
time curl -s -H "Authorization: Bearer alice-token" "http://127.0.0.1:8000/api/certificates/export.csv?q=Learner%201&sort=learner_name&order=desc" -o /tmp/e1.csv && wc -l /tmp/e1.csv
curl -s -H "Authorization: Bearer alice-token" "http://127.0.0.1:8000/api/certificates/export.csv?q=Learner%201&sort=learner_name&order=desc" -o /tmp/e2.csv && cmp /tmp/e1.csv /tmp/e2.csv && echo identical
curl -s -H "Authorization: Bearer alice-token" "http://127.0.0.1:8000/api/certificates/export.csv" -o /tmp/full.csv & sleep 0.2; curl -s -w " %{http_code} %{time_total}s\n" -o /dev/null -H "Authorization: Bearer alice-token" "http://127.0.0.1:8000/api/certificates?q=Learner"; wait
```

Exact row order (including tie order) is checked against the DB in `tests/test_a6_export.py`.

**A7 Revocation audit.** The first call returns `"changed":true` and writes one REVOKE event; the
repeat returns `"changed":false` with no new event. Ten concurrent revokes also produce exactly
one event (tested).

```bash
curl -s -X POST -H "Authorization: Bearer alice-token" http://127.0.0.1:8000/api/certificates/1/revoke
curl -s -X POST -H "Authorization: Bearer alice-token" http://127.0.0.1:8000/api/certificates/1/revoke
curl -s -H "Authorization: Bearer alice-token" http://127.0.0.1:8000/api/certificates/1
# audit: ISSUE, REVOKE
```

## Key decisions

- **Bulk idempotency = one `BEGIN IMMEDIATE` transaction** (`app/bulk.py`). Key lookup, 409 check,
  tenant course check, operation row, certificates, ISSUE audits and the stored result all
  commit together. SQLite's single writer lock serialises same-key callers; later callers find
  the completed row and replay it byte-for-byte. A crash rolls everything back. UNIQUE
  constraints (`(tenant_id, idempotency_key)`, `(tenant_id, course_id, learner_id)`,
  `(certificate_id, action)`) are the backstop. Plain `BEGIN` was mutation-tested: it fails
  A2 with HTTP 500s ([D1](ai/decision-log.md)).
- **Deterministic order: every ORDER BY ends with `c.id <dir>`**, with an explicit test for all
  sort/order pairs. Comparing two exports cannot catch a missing tiebreaker, because SQLite
  returns ties in index order anyway: removing it failed only the explicit test
  ([D2](ai/decision-log.md)).
- **Local date stored at issue time.** `local_date`/`local_datetime` are computed with
  `zoneinfo` from the tenant's IANA zone, so sorting and export use an indexed column.
- **One query builder** (`app/queries.py`) shared by list and export, with a whitelisted sort
  and LIKE escaping, so export always matches the current search and sort.
- **Tenant from the token only.** Every query binds `tenant_id` from the authenticated actor;
  cross-tenant ids get the same 404 as missing ones.
- **Streaming export** on its own WAL read connection (`fetchmany`), so the list stays
  responsive during a 100k export.

## Known risks and gaps

- `learner_name` and `course_title` are copied onto each certificate at issue time. Renaming a
  learner or course later does **not** update existing certificates.
- A tenant's time zone is treated as fixed: `local_date` is computed at issue time. Changing a
  tenant's zone would need a recompute.
- The per-learner `failed` outcome (SAVEPOINT rollback) is implemented but untested: nothing in
  the demo data can trigger it.
- `/api/actors` returns the demo tokens without auth, for the actor picker. Demo only, as
  allowed by the brief ("no login UI").
- `CERT_TEST_BULK_DELAY_MS` adds a delay inside the bulk transaction. It is for tests only
  (unset = no delay) and must never be set in a real deployment.
- SQLite allows one writer at a time: bulk issues and revokes across all tenants serialise. That
  is fine at this scale; a large bulk issue blocks other writes until it commits.
- 409 and 404 for bulk issue are handled in the UI but can't be triggered from the UI alone
  (it never reuses a key across courses and only offers your own courses); use the curl commands.
- `scripts/gen_certs.py` is additive: running it twice gives 200k rows.

## Unfinished work

- No UI automation tests; the UI was checked manually in a browser.
- AI evidence still to be completed by hand: `ai/sessions/` exports, `ai/session-index.csv`,
  session IDs in `ai/decision-log.md`, and the completeness declaration.
