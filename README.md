# Synq AI Procurement Pilot

A Python backend service that ingests supplier-document events and answers procurement questions about payment terms, with revision handling, evidence citations, and company- and role-based access control.

## Features

- Authenticated document event ingestion through `POST /events`.
- Authenticated payment-term queries through `POST /answers`.
- Company-level data isolation.
- Role-based document visibility (`operations` and `finance`).
- Revision-aware document state, including withdrawals.
- Idempotent event processing and duplicate detection.
- Exact evidence extraction from document excerpts.
- PostgreSQL persistence using Neon.
- Database migrations using Alembic.
- Docker-based deployment.

## Technology Stack

- Python
- FastAPI
- SQLAlchemy
- PostgreSQL (Neon)
- Alembic
- Pydantic
- Docker

## Architecture

The service has three main API endpoints:

| Endpoint | Purpose |
|---|---|
| `GET /health` | Health check |
| `POST /events` | Ingest supplier-document events |
| `POST /answers` | Retrieve payment-term answers with evidence |

Feed credentials and reader credentials are stored as hashes. The authenticated credential determines the company and role; clients cannot select their own company identity in the request body.

Document events and document state changes are committed together in a database transaction.

## Event Processing

Supported operations:

- `upsert`: Add or update a document revision.
- `withdraw`: Withdraw a document at a particular revision.

The service handles:

- Repeated event IDs with identical payloads as retries.
- Reused event IDs with changed payloads as conflicts.
- Duplicate document revisions.
- Out-of-order events.
- Stale revisions.
- Withdrawals that prevent older revisions from becoming current again.

Event processing statuses include `applied`, `stale`, `retry`, and `duplicate_revision`.

## Payment-Term Answers

The supported question is:

`What are the payment terms?`

The service:

1. Identifies the authenticated reader's company and role.
2. Finds the latest revision of each matching document.
3. Applies withdrawal and visibility rules.
4. Extracts exact lines matching `Payment terms: net N days.`
5. Compares the evidence across accessible documents.

Possible outcomes:

- `answered`: All supporting evidence agrees.
- `insufficient_evidence`: No usable payment-term evidence is available.
- `conflicting_evidence`: Accessible documents contain different payment terms.

Answers include source citations. The service does not choose a payment term when the evidence conflicts.

## Project Structure

```text
.
├── app/
│   ├── api/
│   │   ├── answers.py
│   │   └── events.py
│   ├── core/
│   │   ├── config.py
│   │   └── security.py
│   ├── db/
│   │   └── database.py
│   ├── models/
│   ├── schemas/
│   └── main.py
├── migrations/
│   └── versions/
├── scripts/
│   ├── seed.py
│   ├── replay.py
│   ├── test_answers.py
│   └── test_concurrency.py
├── tests/
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── alembic.ini
└── README.md
```

## Local Setup

### 1. Clone the repository

```bash
git clone https://github.com/Anush0104/synq-ai-pilot.git
cd synq-ai-pilot
```

### 2. Create and activate a virtual environment

```bash
python -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create your local environment file:

```bash
cp .env.example .env
```

Set your Neon PostgreSQL connection string in `.env`:

```env
DATABASE_URL=your_neon_postgresql_connection_string
DATABASE_HOSTADDR=
```

Keep `.env` and all credentials private. Do not commit them to Git.

`DATABASE_HOSTADDR` is optional and is intended only for local DNS workarounds. Leave it blank for Docker and deployment.

### 5. Run database migrations

```bash
alembic upgrade head
```

### 6. Seed initial companies and credentials

```bash
python -m scripts.seed
```

This creates the sample companies and their feed and reader credentials. The script saves the generated test tokens locally in `.local_credentials.json`.

Run seeding only once on a fresh database.

### 7. Start the API

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

API documentation is available at:

- `http://localhost:8000/docs`
- `http://localhost:8000/redoc`

## Fixture Replay

With the API running and a freshly seeded database, replay the supplied event fixture:

```bash
python -m scripts.replay
```

The fixture includes an intentionally conflicting revision. Its expected HTTP 409 response demonstrates duplicate-revision conflict handling.

Replay against a fresh database for a clean demonstration.

## Running Integration Checks

With the API running and the required database fixture data loaded:

```bash
python -m scripts.test_answers
```

Run the concurrency check:

```bash
python -m scripts.test_concurrency
```

These scripts exercise answer behavior and concurrent event ingestion against PostgreSQL.

## Docker

Build and start the application:

```bash
docker compose up -d --build
```

Check the health endpoint:

```bash
curl http://localhost:8000/health
```

View application logs:

```bash
docker logs synq-api
```

Check the current database migration:

```bash
docker exec synq-api alembic current
```

The Docker startup command applies database migrations before starting Uvicorn. The application uses the Render-provided `PORT` environment variable when available, defaulting to port 8000.

Stop the service:

```bash
docker compose down
```

## Database and Deployment Notes

The application uses Neon PostgreSQL through a SQLAlchemy connection and transaction-scoped database sessions. Alembic manages versioned schema migrations.

The Docker image includes the application and migration files. Database credentials are supplied through environment variables rather than copied into the image.

For deployment, configure `DATABASE_URL` as a private environment variable in the hosting platform. Do not configure the local-only `DATABASE_HOSTADDR` workaround in production.

## Security Considerations

- Bearer-token authentication is required for ingestion and answer endpoints.
- Credentials are stored as SHA-256 hashes.
- Company identity and reader permissions are derived from authenticated credentials.
- Finance-only documents are not exposed to Operations readers.
- Withdrawn and inaccessible latest revisions do not fall back to older document versions.
- Environment files and local credential files are excluded from version control.

## Current Verification

The local implementation has been exercised with:

- Neon PostgreSQL migrations.
- Docker image build and container startup.
- API health check.
- Answer integration scenarios for both companies and reader roles.
- Event retry and conflict scenarios.
- Stale revision and withdrawal behavior.
- Concurrent event ingestion using independent requests.

## Scope and Limitations

The pilot currently supports one payment-term question and extracts evidence using an exact text pattern. It does not use an LLM to infer or generate payment terms.

The health endpoint verifies application availability; it is not a complete database-readiness or monitoring system.

## Development Assistance

AI coding assistance was used during development. The implementation, behavior, database operations, and integration checks were reviewed and exercised by the developer.
