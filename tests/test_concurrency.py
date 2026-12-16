"""Race tests against real Postgres.

Each worker thread uses its own TestClient, so requests run in parallel on
separate pooled database connections. A barrier releases them together.
These would fail with an in-memory store or without the per-company lock.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.database import engine
from app.main import app
from tests.conftest import ask, current_state, upsert

WORKERS = 10


def _race(token, events):
    barrier = threading.Barrier(len(events))

    def send(event):
        with TestClient(app) as c:
            barrier.wait()
            r = c.post("/events", json=event, headers={"Authorization": f"Bearer {token}"})
            body = r.json()
            status = body.get("status") or body["detail"]["code"]
            return event["revision"], r.status_code, status

    with ThreadPoolExecutor(max_workers=len(events)) as pool:
        return list(pool.map(send, events))


def test_parallel_revisions_keep_the_highest(credentials, uid, client):
    doc, supplier = uid("race-doc"), uid("Race Supplier")
    events = [upsert(uid("e"), doc, rev, supplier, rev * 10) for rev in range(1, WORKERS + 1)]
    results = _race(credentials["alder_feed"], events)
    print("\nparallel revisions:", sorted(results))

    assert all(code == 200 for _, code, _ in results)
    assert {s for _, _, s in results} <= {"applied", "stale"}
    # The highest revision is always applied, whatever order the race ran in.
    assert dict((r, s) for r, _, s in results)[WORKERS] == "applied"
    assert current_state("Alder", doc)["revision"] == WORKERS
    with engine.connect() as conn:
        n = conn.scalar(text("SELECT count(*) FROM document_revisions WHERE document_id=:d"), {"d": doc})
    assert n == WORKERS
    assert ask(client, credentials["alder_operations"], supplier).json()["net_days"] == WORKERS * 10


def test_parallel_identical_event_is_applied_once(credentials, uid):
    event = upsert(uid("e"), uid("race-doc"), 1, uid("S"), 30)
    results = _race(credentials["alder_feed"], [dict(event) for _ in range(WORKERS)])
    print("\nparallel retries:", sorted(s for *_, s in results))
    statuses = sorted(s for *_, s in results)
    assert statuses == ["applied"] + ["retry"] * (WORKERS - 1)
    with engine.connect() as conn:
        n = conn.scalar(text("SELECT count(*) FROM ingested_events WHERE event_id=:e"), {"e": event["event_id"]})
    assert n == 1


def test_parallel_conflicting_copies_of_one_revision(credentials, uid):
    doc, supplier = uid("race-doc"), uid("S")
    events = [upsert(uid("e"), doc, 1, supplier, 30 + i) for i in range(WORKERS)]
    results = _race(credentials["alder_feed"], events)
    print("\nparallel conflicts:", sorted((c, s) for _, c, s in results))
    codes = sorted(c for _, c, _ in results)
    assert codes == [200] + [409] * (WORKERS - 1)


def test_parallel_feeds_of_two_companies_do_not_interfere(credentials, uid):
    doc, supplier = uid("race-doc"), uid("Race Supplier")
    alder = [upsert(uid("e"), doc, r, supplier, r) for r in range(1, 6)]
    birch = [upsert(uid("e"), doc, r, supplier, r) for r in range(1, 4)]
    barrier = threading.Barrier(len(alder) + len(birch))

    def send(pair):
        token, event = pair
        with TestClient(app) as c:
            barrier.wait()
            return c.post("/events", json=event, headers={"Authorization": f"Bearer {token}"}).status_code

    jobs = [(credentials["alder_feed"], e) for e in alder] + [(credentials["birch_feed"], e) for e in birch]
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        assert set(pool.map(send, jobs)) == {200}
    assert current_state("Alder", doc)["revision"] == 5
    assert current_state("Birch", doc)["revision"] == 3
