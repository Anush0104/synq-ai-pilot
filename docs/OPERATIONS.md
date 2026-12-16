# Operations note

## Is it ready?

* `GET /health` → 200 means the process is alive (use for liveness only).
* `GET /ready` → 200 `{"status":"ready","migration":"b7d1c2e4a901"}` means it can reach Postgres **and** the schema is at the migration this build expects. A 503 with `database: unreachable` points to a network, credential or Neon compute problem. A 503 with `migration` ≠ `expected_migration` means the code was deployed before `alembic upgrade head`. Point the host's health check at `/ready` so a bad deploy never takes traffic.
* `python -m scripts.smoke --url <url>` does `/ready` plus one real `/answers` read with a demo reader. That is end-to-end proof the deployed app reads Neon.

## Repeated errors after a deploy

1. **Which status code?** The access log has one line per request: `POST /events -> 409 3.1ms`. No bodies or tokens are logged.
   * **401/403 spike**: the feed is using the wrong or rotated token, or a reader token is on `/events`. Check which credential the caller has; nothing is written.
   * **409 spike**: the upstream feed is re-using event IDs or sending different contents for an existing revision. The log line `event rejected company=… event_id=…` names it. It is a data problem upstream, not a service fault. Send the IDs to the feed owner.
   * **422 spike**: the payload shape changed upstream (new field, renamed field). The response body lists the field.
   * **503 on `/events`**: database errors. `log.exception` records the exception type. Nothing was committed, so the feed can safely retry the same events.
2. **Compare with the previous release**: `SELECT status, count(*) FROM ingested_events WHERE received_at > now() - interval '1 hour' GROUP BY 1;` A sudden swing from `applied` to `stale` usually means revisions are going backwards upstream.
3. **Still bad?** Roll back the app image (not the database; see README §4). Migrations are expand-only, so the old image works on the new schema and every event ingested in the meantime is kept.

## Helping the customer verify an answer (for someone who does not read code)

Every answer lists its sources: document ID, revision, and the exact line copied from that document. To check one:

1. Open the document with that ID in the source system and confirm it is that revision (the latest one).
2. Find the quoted line word for word. If it is there, the answer is backed by the document.
3. **"Conflicting evidence"** means two current documents for this supplier state different terms. We deliberately do not pick one. Someone in procurement should decide which contract is in force and withdraw or update the other one in the source system.
4. **"Insufficient evidence"** means no current document *you are allowed to see* states the terms in the standard form. It looks the same whether the supplier is unknown, has no such line, or only has documents restricted to Finance. That is on purpose, so restricted information does not leak. A Finance user may get a different answer.

For support staff, the full trail for a document is in `document_revisions` (every revision received, with `received_at`) and `ingested_events` (what we told the feed each time).

## Known gaps

* **One lock per company.** All events for a company are serialised. Simple and provably correct, but throughput is bounded per company. Next step: lock per `(company, document_id)` with `pg_advisory_xact_lock(hashtext(...))`, still transaction-scoped and pooler-safe, plus `INSERT … ON CONFLICT` on the event table.
* Credentials are created by a seed script. There is no rotation or expiry endpoint yet.
* Only one question, and a strict line format. `Payment terms: Net 30 days`, or terms written in prose, return `insufficient_evidence` (safe, but may frustrate users).
* No rate limiting and no metrics endpoint; observability is the access log.
* The Docker image was built locally on the developer machine using `docker build --no-cache -t synq-ai-pilot:local .`. It was run with Docker Compose and local PostgreSQL; migrations completed and `GET /ready` returned HTTP 200 with database connected and migration `b7d1c2e4a901`. Captured output: `docs/evidence/local_docker_smoke.txt`.

**Next priority:** structured metrics (counts per status per company) and an alert on the share of 409 and 503 responses. This is the fastest way to see a misbehaving feed before the customer does.

## One implementation decision

**The answer reads the `documents` table (current state only), never the revision history.** The tempting query is "the latest revision this reader can see" from history, but that silently falls back to an older Operations revision when the newest one is Finance-only, which is exactly the leak the brief warns about. Filtering *after* choosing the latest revision makes "no fallback" true by construction. `test_operations_never_falls_back_when_latest_is_finance` and the fixture case (Alder Operations sees only `terms-02` for Kite Bearings) guard it.

## One test that catches my own mistake

`tests/test_concurrency.py`. With the `SELECT … FOR UPDATE` on the company row removed, all 4 tests fail. Parallel requests both see "no event yet" or "no revision yet", one of them hits a unique-constraint error (503), and the highest revision is no longer guaranteed. With the lock, they pass on every run. Each worker has its own database connection, so an in-memory or single-connection mock could not show this.
