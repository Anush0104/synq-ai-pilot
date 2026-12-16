"""Event ingestion rules: revisions, withdrawals, retries, conflicts, validation, auth."""
import json

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.conftest import ask, current_state, post_event, table_counts, upsert, withdraw


def test_higher_withdrawal_then_stale_update_stays_withdrawn(client, credentials, uid):
    feed, reader = credentials["alder_feed"], credentials["alder_operations"]
    doc, supplier = uid("doc"), uid("Supplier")

    assert post_event(client, feed, upsert(uid("e"), doc, 3, supplier, 30))[1]["status"] == "applied"
    assert post_event(client, feed, withdraw(uid("e"), doc, 5))[1]["status"] == "applied"
    # Delayed older upsert after the withdrawal marker.
    assert post_event(client, feed, upsert(uid("e"), doc, 4, supplier, 45))[1]["status"] == "stale"

    state = current_state("Alder", doc)
    assert (state["revision"], state["withdrawn"]) == (5, True)
    assert ask(client, reader, supplier).json()["status"] == "insufficient_evidence"

    # A genuinely newer upsert may restore it.
    assert post_event(client, feed, upsert(uid("e"), doc, 6, supplier, 60))[1]["status"] == "applied"
    body = ask(client, reader, supplier).json()
    assert (body["status"], body["net_days"]) == ("answered", 60)


def test_withdraw_arriving_before_any_upsert_blocks_older_upserts(client, credentials, uid):
    feed = credentials["alder_feed"]
    doc, supplier = uid("doc"), uid("Supplier")
    assert post_event(client, feed, withdraw(uid("e"), doc, 2))[1]["status"] == "applied"
    assert post_event(client, feed, upsert(uid("e"), doc, 1, supplier, 30))[1]["status"] == "stale"
    assert current_state("Alder", doc)["withdrawn"] is True


def test_retry_ignores_key_order_and_is_not_reapplied(client, credentials, uid):
    feed = credentials["alder_feed"]
    event = upsert(uid("e"), uid("doc"), 1, uid("Supplier"), 30)
    assert post_event(client, feed, event)[1]["status"] == "applied"
    before = table_counts()

    reordered = json.dumps(dict(reversed(list(event.items()))))
    r = client.post(
        "/events", content=reordered,
        headers={"Authorization": f"Bearer {feed}", "Content-Type": "application/json"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "retry"
    assert r.json()["original_status"] == "applied"
    assert table_counts() == before


def test_retry_of_a_stale_event_is_still_retry(client, credentials, uid):
    feed = credentials["alder_feed"]
    doc, supplier = uid("doc"), uid("Supplier")
    post_event(client, feed, upsert(uid("e"), doc, 5, supplier, 30))
    stale = upsert(uid("e"), doc, 2, supplier, 45)
    assert post_event(client, feed, stale)[1]["status"] == "stale"
    assert post_event(client, feed, stale)[1]["status"] == "retry"


def test_same_event_id_changed_contents_is_409(client, credentials, uid):
    feed = credentials["alder_feed"]
    event = upsert(uid("e"), uid("doc"), 1, uid("Supplier"), 30)
    post_event(client, feed, event)
    code, body = post_event(client, feed, {**event, "excerpt": "Payment terms: net 45 days."})
    assert code == 409 and body["detail"]["code"] == "event_id_reused"
    # Changing only the revision is also a changed payload.
    code, _ = post_event(client, feed, {**event, "revision": 2})
    assert code == 409


def test_new_id_same_revision_same_fields_is_duplicate_revision(client, credentials, uid):
    feed = credentials["alder_feed"]
    event = upsert(uid("e"), uid("doc"), 1, uid("Supplier"), 30)
    post_event(client, feed, event)
    code, body = post_event(client, feed, {**event, "event_id": uid("e")})
    assert (code, body["status"]) == (200, "duplicate_revision")


def test_new_id_same_revision_different_fields_is_409_even_when_stale(client, credentials, uid):
    feed = credentials["alder_feed"]
    doc, supplier = uid("doc"), uid("Supplier")
    post_event(client, feed, upsert(uid("e"), doc, 1, supplier, 30))
    post_event(client, feed, upsert(uid("e"), doc, 2, supplier, 30))  # rev 1 now stale
    for change in ({"excerpt": "Payment terms: net 31 days."}, {"visibility": "finance"}, {"supplier": "Other"}):
        code, body = post_event(client, feed, {**upsert(uid("e"), doc, 1, supplier, 30), **change})
        assert code == 409 and body["detail"]["code"] == "revision_conflict"
    # Withdraw vs upsert at the same revision also conflicts.
    code, _ = post_event(client, feed, withdraw(uid("e"), doc, 1))
    assert code == 409
    assert current_state("Alder", doc)["revision"] == 2


@pytest.mark.parametrize(
    "mutate",
    [
        lambda e: {k: v for k, v in e.items() if k != "supplier"},
        lambda e: {k: v for k, v in e.items() if k != "excerpt"},
        lambda e: {**e, "visibility": "public"},
        lambda e: {**e, "operation": "delete"},
        lambda e: {**e, "revision": 0},
        lambda e: {**e, "revision": -1},
        lambda e: {**e, "revision": "2"},
        lambda e: {**e, "revision": 1.5},
        lambda e: {**e, "revision": True},
        lambda e: {**e, "revision": 2**31},
        lambda e: {**e, "event_id": ""},
        lambda e: {**e, "event_id": "   "},
        lambda e: {**e, "document_id": ""},
        lambda e: {**e, "company": "Birch"},
        lambda e: {"event_id": e["event_id"], "document_id": e["document_id"], "revision": 9,
                   "operation": "withdraw", "supplier": "X"},
    ],
)
def test_malformed_events_are_4xx_and_change_nothing(client, credentials, uid, mutate):
    feed = credentials["alder_feed"]
    before = table_counts()
    code, _ = post_event(client, feed, mutate(upsert(uid("e"), uid("doc"), 1, "S", 30)))
    assert 400 <= code < 500
    assert table_counts() == before


@pytest.mark.parametrize("body", ["not json", "[]", '"x"', "{}"])
def test_non_object_bodies_are_4xx(client, credentials, body):
    before = table_counts()
    r = client.post("/events", content=body, headers={
        "Authorization": f"Bearer {credentials['alder_feed']}", "Content-Type": "application/json"})
    assert 400 <= r.status_code < 500
    assert table_counts() == before


def test_database_error_rolls_back_and_retry_succeeds(client, credentials, uid, monkeypatch):
    feed = credentials["alder_feed"]
    event = upsert(uid("e"), uid("doc"), 1, uid("Supplier"), 30)
    before = table_counts()

    real_commit = Session.commit
    calls = {"n": 0}

    def failing_commit(self):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("COMMIT", {}, Exception("connection lost"))
        return real_commit(self)

    monkeypatch.setattr(Session, "commit", failing_commit)
    code, body = post_event(client, feed, event)
    assert code == 503
    assert table_counts() == before          # nothing half-written

    code, body = post_event(client, feed, event)  # caller retries the same event
    assert (code, body["status"]) == (200, "applied")


# ---- authentication / tenancy ----

def test_missing_or_bad_token_is_401(client, uid):
    event = upsert(uid("e"), uid("doc"), 1, "S", 30)
    assert client.post("/events", json=event).status_code == 401
    assert client.post("/events", json=event, headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.post("/answers", json={"supplier": "S", "question": "What are the payment terms?"}).status_code == 401


@pytest.mark.parametrize("reader", ["alder_operations", "alder_finance", "birch_finance"])
def test_reader_cannot_ingest(client, credentials, uid, reader):
    before = table_counts()
    code, _ = post_event(client, credentials[reader], upsert(uid("e"), uid("doc"), 1, "S", 30))
    assert code == 403
    assert table_counts() == before


def test_feed_cannot_read_answers(client, credentials):
    assert ask(client, credentials["alder_feed"], "Kite Bearings").status_code == 403


def test_company_comes_from_credential_not_body(client, credentials, uid):
    """Birch writes the same document_id / supplier; Alder never sees it."""
    supplier, doc = uid("Shared Supplier"), uid("shared-doc")
    code, _ = post_event(client, credentials["birch_feed"], upsert(uid("e"), doc, 1, supplier, 15))
    assert code == 200
    assert current_state("Alder", doc) is None
    for reader in ("alder_operations", "alder_finance"):
        body = ask(client, credentials[reader], supplier).json()
        assert body["status"] == "insufficient_evidence" and body["citations"] == []
    assert ask(client, credentials["birch_operations"], supplier).json()["net_days"] == 15

    # Alder writes the same doc at a higher revision; Birch is untouched.
    post_event(client, credentials["alder_feed"], upsert(uid("e"), doc, 7, supplier, 99))
    assert current_state("Birch", doc)["revision"] == 1
    assert ask(client, credentials["birch_finance"], supplier).json()["net_days"] == 15


def test_operations_never_falls_back_when_latest_is_finance(client, credentials, uid):
    feed = credentials["alder_feed"]
    doc, supplier = uid("doc"), uid("Supplier")
    post_event(client, feed, upsert(uid("e"), doc, 1, supplier, 30, "operations"))
    post_event(client, feed, upsert(uid("e"), doc, 2, supplier, 45, "finance"))
    ops = ask(client, credentials["alder_operations"], supplier).json()
    assert ops["status"] == "insufficient_evidence" and ops["citations"] == []
    fin = ask(client, credentials["alder_finance"], supplier).json()
    assert (fin["net_days"], fin["citations"][0]["revision"]) == (45, 2)


def test_newer_revision_of_one_document_does_not_overrule_another(client, credentials, uid):
    feed, reader = credentials["alder_feed"], credentials["alder_operations"]
    supplier = uid("Supplier")
    post_event(client, feed, upsert(uid("e"), uid("docA"), 9, supplier, 30))
    post_event(client, feed, upsert(uid("e"), uid("docB"), 1, supplier, 60))
    assert ask(client, reader, supplier).json()["status"] == "conflicting_evidence"


def test_line_matching_is_strict(client, credentials, uid):
    feed, reader = credentials["alder_feed"], credentials["alder_operations"]
    bad = [
        "payment terms: net 30 days.",      # case
        " Payment terms: net 30 days.",     # leading space
        "Payment terms: net 30 days",       # no period
        "Payment terms: net 0 days.",       # not positive
        "Payment terms: net 30 days. Extra",
        "Note - Payment terms: net 30 days.",
    ]
    for text_line in bad:
        supplier = uid("Supplier")
        event = upsert(uid("e"), uid("doc"), 1, supplier, 30)
        event["excerpt"] = f"Header.\n{text_line}\nFooter."
        post_event(client, feed, event)
        assert ask(client, reader, supplier).json()["status"] == "insufficient_evidence", text_line

    # Two agreeing lines in one doc -> answered with two citations; CRLF ok.
    supplier = uid("Supplier")
    event = upsert(uid("e"), uid("doc"), 1, supplier, 30)
    event["excerpt"] = "A\r\nPayment terms: net 30 days.\r\nB\nPayment terms: net 30 days."
    post_event(client, feed, event)
    body = ask(client, reader, supplier).json()
    assert body["status"] == "answered" and len(body["citations"]) == 2
