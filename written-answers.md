### 1.

**Why it fails:** During a rolling deployment, old and new instances run simultaneously. Dropping `display_name` too early breaks old instances, while deploying code that expects `full_name` before it exists breaks new ones. If both columns exist but each version writes to only one, their values can drift. Dropping the old column also removes the rollback path.

**How to solve it:**

1. Add `full_name` as a nullable column.
2. Deploy code that writes to both columns but reads from `display_name`.
3. Backfill `full_name` in batches and verify consistency.
4. Deploy code that reads from `full_name` but still writes to both.
5. Make `full_name` NOT NULL, then stop writing to `display_name`.
6. Drop `display_name` in a later release, after the rollback window.

Each step remains rollback-able with the previous version.

### 2.

**Why it fails:** A's stale write lands after B deletes the cache entry. A shorter TTL only reduces the stale window; it doesn't prevent the race. It also increases cache misses and database load.

**How to solve it: Use leases with atomic invalidation.**

- On a cache miss, apply a lease atomically, then read from the primary database.
- Populate the cache using compare-and-set, only if the lease is still valid.
- On revocation, commit to the database, invalidate the lease, and write `REVOKED` to the cache.
- Return success only after the cache update succeeds.

B invalidates A's lease, so A's stale write is rejected. Subsequent reads see `REVOKED`.

### 3.

**Why it fails:** Normally, 1,000 req/s × 20 ms requires 20 workers, within A's capacity of 50.

When B takes 2 seconds to respond, every call exceeds A's 100 ms timeout. With 4 attempts per `/report` request, each request consumes up to 400 ms. At 1,000 req/s, that's 400 concurrent workers, far beyond capacity.

The queue grows, affecting unrelated endpoints too. Retries make things worse by keeping A's workers busy and adding load to B, which continues processing timed-out requests.

**How to solve it:**

- **Concurrency limit:** Cap `/report` at 25 of A's 50 workers. Reject excess requests immediately, leaving capacity for other endpoints.
- **Circuit breaker:** Stop calling B when its failure rate gets too high, giving it time to recover.
- **Retries:** Set one overall deadline, allow at most one retry, don't retry timeouts, and enforce a fleet-wide retry budget.

The concurrency limit protects other endpoints while the circuit breaker takes effect.
