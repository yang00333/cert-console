# Decision log

Session IDs refer to rows in `ai/session-index.csv` (to be filled from the session export).

## D1. A2 concurrency test did not detect a broken lock: added a race-widening test seam

- **Session:** Claude Code desktop session (planning + steps 1–3); ID to be filled from export.
- **Context:** Bulk issue runs as one SQLite transaction opened with `BEGIN IMMEDIATE`, so
  concurrent requests with the same Idempotency-Key serialise and later ones replay the stored
  result (AGENTS.md rules 4–5). AGENTS.md requires one mutation check: swap to plain `BEGIN`
  and confirm the A2 test fails.
- **What happened (AI output corrected):** with plain `BEGIN`, the A2 concurrent test
  (20 callers released by a `threading.Barrier`) still **passed** (`1 passed`, commit
  `50b0038` + one-line mutation). The transaction takes ~1 ms, so requests never overlapped
  inside SQLite; the test could not tell a correct lock from a broken one.
- **Fix:** `app/bulk.py` reads `CERT_TEST_BULK_DELAY_MS` (unset in normal runs = no delay) and
  sleeps right after the "key not found" check, inside the transaction. The bulk test module
  starts its own server with 150 ms.
- **Verification (one run each, as agreed):**
  - Real code (`BEGIN IMMEDIATE`) + seam: full suite `30 passed`.
  - Mutation (`BEGIN`) + seam: A2 concurrent test **failed**: responses were HTTP 500
    (SQLITE_BUSY on read→write upgrade). The UNIQUE constraints prevented duplicate rows, but
    callers got errors instead of the shared result, which violates A2.
  - Restored `BEGIN IMMEDIATE`: full suite `30 passed`.
- **Tradeoff:** a test-only env var in production code, accepted over a probabilistic
  many-iteration race test (slower and still flaky to detect).
- **Commit:** the commit that adds this file.

## D2. A6 tiebreaker: only the explicit ORDER BY check catches its removal

- **Session:** same Claude Code desktop session (step 4); ID to be filled from export.
- **Decision (user correction to the AI plan):** the plan relied on "export twice and compare"
  to prove stable ordering. The user pointed out SQLite returns ties in id order by accident, so
  that comparison cannot detect a missing tiebreaker, and required DESC sorts on heavily tied
  fields plus an explicit check that every ORDER BY ends with `c.id`.
- **Mutation (one run, as agreed):** removed `, c.id {direction}` from
  `app/queries.py::order_by_clause` on top of commit `59b42c2`.
  - Result: `8 failed, 29 passed`. All 8 failures are the explicit
    `test_every_order_by_ends_with_id_tiebreaker` cases.
  - Every A6 integration test still **passed** (100k rows; DESC learner_name ~500-row ties,
    DESC issue_date ~1,100-row ties, DESC course_title ~10,000-row ties; exact expected order
    + repeat-identical), as did the A5 local-date sort test. SQLite walks the
    `(tenant_id, <col>, id)` indexes, so ties come out in id order in both directions with or
    without the tiebreaker.
  - Restored with `git checkout app/queries.py`; suite back to `37 passed`.
- **Takeaway:** the user's concern was correct. The explicit check is the real guard; the
  integration test guards exact rows, order of non-tied keys, and repeatability.
- **Commit:** the commit that adds this entry.
