# Synq AI procurement pilot: payment terms with evidence

A small Python service for the Synq FDE exercise. It ingests a supplier-document
feed (`POST /events`) and answers *"What are the payment terms?"* for a supplier
with exact source citations (`POST /answers`). It is built for the hard cases:
out-of-order, duplicate and withdrawn documents, two companies that share
supplier names and document IDs, and Finance-only documents.

Stack: Python 3.12, FastAPI, SQLAlchemy 2, psycopg 3, Alembic, Neon Postgres, Docker.
The answer logic is deterministic (a strict line match, no model).

* [Operations note](docs/OPERATIONS.md): readiness, diagnosing errors, verifying an answer for the customer, gaps, decisions.
* [Evidence](docs/evidence/): replay output, answer matrix, final DB state, test run, migration rehearsal.

---

## 1. Quick start (local Postgres, about 2 minutes)

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt          # pinned versions

cp .env.example .env                         # then edit; .env is git-ignored
# for local work both URLs can point at the same local database:
#   DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/synq
#   MIGRATION_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/synq

alembic upgrade head                         # versioned migrations (uses MIGRATION_DATABASE_URL)
python -m scripts.seed                       # 2 companies, 6 credentials -> .local_credentials.json (0600, git-ignored)
uvicorn app.main:app --port 8000

# second terminal
python -m scripts.replay                     # fixture replay, one line per request, in file order
python -m scripts.smoke                      # /ready + one real /answers read
```

Expected replay result (full output in `docs/evidence/local_replay.txt`):

```
line  feed        event_id doc       rev  http  status
   1  alder_feed  evt-001  terms-01    1  200   applied
   2  birch_feed  evt-001  terms-01    1  200   applied
   3  alder_feed  evt-002  terms-01    3  200   applied
   4  alder_feed  evt-003  terms-01    2  200   stale
   5  alder_feed  evt-002  terms-01    3  200   retry
   6  alder_feed  evt-004  terms-01    2  200   duplicate_revision
   7  alder_feed  evt-005  terms-02    1  200   applied
   8  alder_feed  evt-006  terms-03    4  200   applied
   9  alder_feed  evt-007  terms-03    3  200   stale
  10  alder_feed  evt-008  terms-04    1  200   applied
  11  alder_feed  evt-009  terms-05    2  200   applied
  12  alder_feed  evt-010  terms-01    2  409   revision_conflict
```

Running the replay again gives `retry` for lines 1–11 and the same 409 for line 12.
The replay always continues past errors. Use a fresh database for a clean run.

### Tests (real Postgres, no mocks)

```bash
createdb synq_test     # or create a Neon branch; the suite DROPS and recreates its schema
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/synq_test pytest -v -s
```

The suite migrates a fresh schema, seeds credentials in memory (never written
to disk), replays `events.jsonl` through the real API, then runs 57 tests:

| File | What it proves |
|---|---|
| `tests/test_fixture_replay.py` | exact per-line statuses, final state, second replay, answer matrix for all 4 readers |
| `tests/test_events.py` | higher withdrawal then stale update; withdraw-first; retries (key order ignored, not reapplied); 409 on changed event; duplicate vs conflicting revision (including stale); 15 malformed inputs change nothing; DB failure rolls back and the retry succeeds; 401/403; wrong-company and wrong-role isolation; no fallback to older revisions; strict line matching |
| `tests/test_concurrency.py` | 10 threads behind a barrier, each with its **own DB connection**: parallel revisions keep the highest; the same event 10× is applied once; 10 conflicting copies give 1 applied + 9×409; two companies in parallel do not interfere |

The concurrency tests fail (4 of 4) if the per-company lock is removed. See the operations note.

---

## 2. API

All endpoints except `/health` and `/ready` need `Authorization: Bearer <token>`.
The token alone decides the company and the role. Request bodies have no company field.

### `POST /events`: feed credentials only

```bash
curl -s -X POST "$API/events" -H "Authorization: Bearer $ALDER_FEED" \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"evt-100","document_id":"terms-09","revision":1,"operation":"upsert",
       "supplier":"Kite Bearings","visibility":"operations",
       "excerpt":"Schedule.\nPayment terms: net 30 days."}'
# {"status":"applied","event_id":"evt-100","document_id":"terms-09","revision":1}
```

| Situation | HTTP | `status` |
|---|---|---|
| New revision ≥ current (or first) | 200 | `applied` |
| New revision < current (including below a withdrawal marker) | 200 | `stale` (kept in history, current state unchanged) |
| Same `event_id`, same JSON (any key order) | 200 | `retry` (+ `original_status`, nothing reapplied) |
| New `event_id`, same document + revision + business fields | 200 | `duplicate_revision` |
| Same `event_id`, different contents | 409 | `detail.code = event_id_reused` |
| New `event_id`, same document + revision, different business fields (even if stale) | 409 | `detail.code = revision_conflict` |
| Malformed / unknown field / wrong types / withdraw with content fields | 422 | nothing written |
| Missing or unknown token | 401 | |
| Reader token | 403 | |
| Database error | 503 | nothing written; retry the same event |

### `POST /answers`: reader credentials only

```bash
curl -s -X POST "$API/answers" -H "Authorization: Bearer $ALDER_FINANCE" \
  -H 'Content-Type: application/json' \
  -d '{"supplier":"Kite Bearings","question":"What are the payment terms?"}'
```
```json
{"status":"conflicting_evidence","supplier":"Kite Bearings","question":"What are the payment terms?","net_days":null,
 "citations":[{"document_id":"terms-01","revision":3,"line":"Payment terms: net 45 days.","net_days":45},
              {"document_id":"terms-02","revision":1,"line":"Payment terms: net 30 days.","net_days":30}]}
```

* Question: only `What are the payment terms?` (case and surrounding whitespace ignored). Anything else returns **422** `{"detail":{"status":"unsupported_question",...}}`.
* Supplier: case-insensitive exact match after trimming. `"Kite"` does not match `"Kite Bearings"`.
* Each document contributes only its **current** (highest) revision. If that revision is withdrawn, or Finance-only and the reader is Operations, the document contributes nothing. There is no fallback to older revisions.
* A supporting line must be exactly `Payment terms: net N days.` on its own line, with N a positive integer.
* `answered` (all lines agree, `net_days` set) · `conflicting_evidence` (`net_days: null`, all citations) · `insufficient_evidence` (no citations). An unknown supplier and a supplier whose only evidence is restricted return the **identical** 200 response.

`GET /health` = process is alive. `GET /ready` = database reachable **and** schema at the migration this build expects (otherwise 503).

---

## 3. Design

**Tables** (`migrations/versions/`): `companies`, `feed_credentials` and `reader_credentials` (SHA-256 token hashes), `ingested_events` (one row per accepted event_id, canonical payload, status), `document_revisions` (every revision ever accepted, including stale ones, so a conflicting copy of a stale revision is still detected), `documents` (exactly one row per company + document: the current state, or a withdrawal tombstone).

**One transaction per event** (`app/api/events.py`):

1. `SELECT … FROM companies WHERE id = :company FOR UPDATE`. This serialises ingestion per company. Different companies never wait for each other.
2. Look up `(company, event_id)`. Same canonical payload means `retry`; otherwise 409.
3. Look up `(company, document_id, revision)` in history. Same business fields means `duplicate_revision`; otherwise 409.
4. Insert the revision into history. If it is higher than the current row, overwrite `documents`; otherwise it is `stale`.
5. Insert the `ingested_events` row and `COMMIT`. All writes commit together or not at all.

Unique constraints on `(company_id, event_id)` and `(company_id, document_id, revision)` back this up, so even a logic bug cannot create two rows.

**Pooled vs direct connections.** The API uses Neon's **pooled** endpoint (`-pooler` host, PgBouncer in transaction mode). That is right for many short HTTP transactions. Alembic uses the **direct** endpoint (`MIGRATION_DATABASE_URL`), as Neon recommends for schema changes. The transaction design **does not depend on session state**. The only lock is a row lock that lives inside the transaction. There are no advisory session locks, `SET`s or temp tables. psycopg's automatic prepared statements are turned off (`prepare_threshold=None`), so nothing assumes the same server connection across transactions.

**Secrets.** Database URLs come from environment variables (`.env` locally, the host's secret store in deployment). Demo tokens are generated by `scripts.seed` with `secrets.token_urlsafe(32)`. Only their hashes are stored, and the raw values go to a 0600, git- and docker-ignored file. Logs carry method, path, status, timing, company id, event id and outcome, never bodies, tokens, supplier names or excerpts (`docs/evidence/`: grep of the server log for tokens, supplier names and excerpts = 0 hits).

---

## 4. Deploy to Neon

Requires a Neon project and any container host (Render, Fly.io, Cloud Run…). Commands use `neonctl` and Render as an example.

```bash
# 1. Two connection strings from the Neon console (Connect -> toggle "Connection pooling")
#    pooled  -> DATABASE_URL            (API runtime)
#    direct  -> MIGRATION_DATABASE_URL  (alembic only)

# 2. Rehearse the migration on a throwaway branch first
neonctl branches create --name rehearsal-$(date +%s) --parent main
MIGRATION_DATABASE_URL="$(neonctl connection-string rehearsal-... )" \
DATABASE_URL="$MIGRATION_DATABASE_URL" alembic upgrade head --sql   # review the SQL
MIGRATION_DATABASE_URL=... DATABASE_URL=... alembic upgrade head && alembic downgrade -1 && alembic upgrade head
neonctl branches delete rehearsal-...

# 3. Migrate main (direct URL), then seed once
MIGRATION_DATABASE_URL=<direct> DATABASE_URL=<direct> alembic upgrade head
DATABASE_URL=<pooled> python -m scripts.seed --out ~/synq-demo-creds.json

# 4. Build and deploy the container. Set DATABASE_URL (pooled) as a secret env var on the host.
docker build -t synq-pilot .
#   Render: New Web Service -> Docker -> this repo; env DATABASE_URL=<pooled>; health check path /ready

# 5. Prove it reads Neon, then replay the fixture
python -m scripts.smoke  --url https://<service-url> --credentials ~/synq-demo-creds.json
python -m scripts.replay --url https://<service-url> --credentials ~/synq-demo-creds.json
```

The image does **not** run migrations on start. Migrations are a separate, explicit release step on the direct connection.

### Stopping a bad release without losing data

Migrations are **expand-only** (add columns, tables and indexes; never drop or rename in the same release). So the previous image runs fine against the new schema. To stop a bad release, **roll back the app only**: redeploy the previous image or tag (Render: "Rollback" to the previous deploy). **Do not** restore a Neon branch or point-in-time snapshot to undo a release, because that would delete events ingested since. Neon's restore is for data corruption, not for code rollbacks. If ingestion itself is misbehaving, pause the feed credential (or return 503 so the feed retries later). The feed resends with the same `event_id`, and the service accepts it idempotently once fixed.

### Fallback: local containers (if hosting or Neon is unavailable)

```bash
docker compose up -d db
docker compose run --rm migrate
docker compose run --rm seed       # writes ./.local_credentials.json
docker compose up -d api
docker compose run --rm replay
docker compose run --rm smoke
```

The same image and the same commands run against a Postgres 16 container instead of Neon.

### Deployment evidence

* Production Neon smoke check: `GET /ready -> 200` (database connected, migration `b7d1c2e4a901`); `POST /answers -> 200`, `answered`, `net_days=30`, one citation. See `docs/evidence/`.
* Neon `synq-rehearsal` branch: downgrade and upgrade both succeeded; final migration `b7d1c2e4a901 (head)`. See `docs/evidence/migration_rehearsal.txt`.
* Demo access: shared privately with the reviewer, not in this repo.

---

## 5. AI assistance disclosure

A coding assistant helped me plan and implement parts of the Python API, database migrations, tests, and documentation, and helped debug deployment issues. I personally ran the 57-test suite, local and production smoke checks, fixture replay against the deployed service, and a rollback/re-apply rehearsal on a separate Neon branch. I reviewed the resulting command outputs and verified the deployed readiness and answer responses.
