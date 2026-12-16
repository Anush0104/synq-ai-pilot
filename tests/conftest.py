"""Test setup: a real, disposable Postgres database.

Set TEST_DATABASE_URL to a throwaway database (local Postgres or a Neon
branch). The suite DROPS and recreates its `public` schema, runs the Alembic
migrations, seeds credentials in memory (never written to disk) and replays
events.jsonl through the real API before any test runs.
"""
import os
import uuid
from pathlib import Path

import pytest

TEST_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_URL:
    raise pytest.UsageError(
        "Set TEST_DATABASE_URL to a disposable Postgres database, e.g. "
        "postgresql://postgres:postgres@127.0.0.1:5432/synq_test"
    )
# Must happen before the app is imported: the engine reads these at import.
os.environ["DATABASE_URL"] = TEST_URL
os.environ["MIGRATION_DATABASE_URL"] = TEST_URL

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db.database import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from scripts.replay import replay  # noqa: E402
from scripts.seed import create_demo_credentials  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "events.jsonl"
QUESTION = "What are the payment terms?"


def _fresh_schema():
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def credentials():
    _fresh_schema()
    with SessionLocal() as db:
        return create_demo_credentials(db)


@pytest.fixture(scope="session")
def client(credentials):
    with TestClient(app) as c:
        yield c


def post_event(client, token, event):
    r = client.post("/events", json=event, headers={"Authorization": f"Bearer {token}"})
    return r.status_code, r.json()


def ask(client, token, supplier, question=QUESTION):
    return client.post(
        "/answers",
        json={"supplier": supplier, "question": question},
        headers={"Authorization": f"Bearer {token}"},
    )


@pytest.fixture(scope="session")
def fixture_replay(client, credentials):
    """First replay of events.jsonl, in file order, one request per line."""
    lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    return replay(lines, lambda e, t: post_event(client, t, e), credentials)


@pytest.fixture(scope="session", autouse=True)
def _replay_fixture_first(fixture_replay):
    """Replay events.jsonl on the fresh database before any other test."""


@pytest.fixture
def uid():
    return lambda prefix: f"{prefix}-{uuid.uuid4().hex[:10]}"


def upsert(event_id, document_id, revision, supplier, days, visibility="operations"):
    return {
        "event_id": event_id,
        "document_id": document_id,
        "revision": revision,
        "operation": "upsert",
        "supplier": supplier,
        "visibility": visibility,
        "excerpt": f"Schedule.\nPayment terms: net {days} days.",
    }


def withdraw(event_id, document_id, revision):
    return {
        "event_id": event_id,
        "document_id": document_id,
        "revision": revision,
        "operation": "withdraw",
    }


def current_state(company, document_id):
    """Read the documents row straight from Postgres."""
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT d.revision, d.operation, d.withdrawn, d.supplier, d.visibility "
                "FROM documents d JOIN companies c ON c.id = d.company_id "
                "WHERE c.name = :c AND d.document_id = :d"
            ),
            {"c": company, "d": document_id},
        ).one_or_none()
    return None if row is None else dict(row._mapping)


def table_counts():
    with engine.connect() as conn:
        return {
            t: conn.scalar(text(f"SELECT count(*) FROM {t}"))
            for t in ("ingested_events", "document_revisions", "documents")
        }
