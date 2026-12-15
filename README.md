# Certificate Admin Console

Internal admin console for a multi-tenant training platform: review completions, bulk-issue,
revoke, and export certificates. FastAPI + SQLite backend, Vue 3 (vendored, no build step) frontend.

## Quick start

```bash
python3 start.py          # creates .venv, installs deps, seeds demo DB if absent, serves on http://127.0.0.1:8000
python3 start.py --reset  # wipe and re-seed demo data
```

Verify (starts a real uvicorn server on a temp DB):

```bash
.venv/bin/python -m pytest -q
```

## Actors

No login UI. Send `Authorization: Bearer <token>`:

| Admin | Tenant | Token |
|---|---|---|
| alice@east.test | East (Australia/Sydney) | `alice-token` |
| bob@west.test | West (Australia/Perth) | `bob-token` |

## Acceptance scenarios A1–A7

_TODO: reproduction steps._

## Known risks and defects

- `learner_name` and `course_title` are copied onto each certificate at issue time (so sort and
  export use indexed columns without joins). Renaming a learner or course later does **not**
  update existing certificates.
- A tenant's time zone is treated as fixed: `local_date` is computed at issue time. Changing a
  tenant's zone would require recomputing it.

## Unfinished work

_TODO._
