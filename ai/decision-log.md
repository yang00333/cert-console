# Decision log

Session IDs refer to rows in `ai/session-index.csv`. All times are UTC.

## D1. A2 concurrency test did not detect a broken lock: added a race-widening test seam

- **Session:** `a330035d-3374-4db0-a4eb-96a3d420588d` (Claude Code desktop, claude-opus-5-5), steps 1–3.
- **Time:** 2026-12-15T06:40:30Z (commit `8605a0e`).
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
- **Commit:** `8605a0e`.

## D2. A6 tiebreaker: only the explicit ORDER BY check catches its removal

- **Session:** `a330035d-3374-4db0-a4eb-96a3d420588d`, step 4.
- **Time:** 2026-12-15T06:48:46Z (commit `35ed019`).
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
- **Commit:** `35ed019` (step 4 code in `59b42c2`).

## D3. Accepted: BEGIN IMMEDIATE for bulk-issue idempotency

- **Session:** `a330035d-3374-4db0-a4eb-96a3d420588d`, planning and step 3.
- **Time:** 2026-12-15T06:39:20Z (commit `50b0038`).
- **Suggestion (accepted as proposed):** the AI plan ran each bulk issue as one SQLite transaction
  opened with `BEGIN IMMEDIATE`: key lookup, 409 check, tenant course check, certificates, ISSUE
  audits and the stored result commit together, so same-key callers serialise on the writer lock
  and replay the stored result. The plan named the failure mode of a plain `BEGIN`
  (read→write upgrade fails with SQLITE_BUSY without waiting).
- **Verification:** the D1 mutation check. With the race made reliable, plain `BEGIN` fails A2
  with HTTP 500s; `BEGIN IMMEDIATE` passes (`30 passed`). Also checked manually with curl: 10
  concurrent same-key requests gave one `operation_id`, all 200, and one `bulk_operations` row.
- **Commit:** `50b0038` (implementation), `8605a0e` (verification).
