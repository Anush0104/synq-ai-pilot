
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app


def feed_headers(token):
    return {"Authorization": f"Bearer {token}"}


def upsert_event(event_id, document_id, revision, supplier, days):
    return {
        "event_id": event_id,
        "document_id": document_id,
        "revision": revision,
        "operation": "upsert",
        "supplier": supplier,
        "visibility": "operations",
        "excerpt": f"Payment terms: net {days} days.",
    }


def send_event(client, token, event):
    return client.post(
        "/events",
        json=event,
        headers=feed_headers(token),
    )


def test_identical_event_retry(client, credentials, unique_id):
    token = credentials["alder_feed"]
    event = upsert_event(
        unique_id("retry-event"),
        unique_id("retry-doc"),
        1,
        unique_id("Retry Supplier"),
        30,
    )

    first = send_event(client, token, event)
    second = send_event(client, token, event)

    assert first.status_code == 200
    assert first.json()["status"] == "applied"

    assert second.status_code == 200
    assert second.json()["status"] == "retry"


def test_changed_payload_for_same_event_id_conflicts(
    client, credentials, unique_id
):
    token = credentials["alder_feed"]
    event = upsert_event(
        unique_id("changed-event"),
        unique_id("changed-doc"),
        1,
        unique_id("Changed Supplier"),
        30,
    )

    first = send_event(client, token, event)
    assert first.status_code == 200

    changed_event = {**event, "excerpt": "Payment terms: net 45 days."}
    second = send_event(client, token, changed_event)

    assert second.status_code == 409


def test_identical_document_revision_with_new_event_id_is_duplicate(
    client, credentials, unique_id
):
    token = credentials["alder_feed"]
    document_id = unique_id("duplicate-doc")
    supplier = unique_id("Duplicate Supplier")

    first_event = upsert_event(
        unique_id("duplicate-event"),
        document_id,
        1,
        supplier,
        30,
    )
    second_event = {
        **first_event,
        "event_id": unique_id("duplicate-event"),
    }

    first = send_event(client, token, first_event)
    second = send_event(client, token, second_event)

    assert first.status_code == 200
    assert first.json()["status"] == "applied"

    assert second.status_code == 200
    assert second.json()["status"] == "duplicate_revision"


def test_conflicting_content_for_same_revision_returns_409(
    client, credentials, unique_id
):
    token = credentials["alder_feed"]
    event = upsert_event(
        unique_id("conflict-event"),
        unique_id("conflict-doc"),
        1,
        unique_id("Conflict Supplier"),
        30,
    )

    first = send_event(client, token, event)
    assert first.status_code == 200

    conflicting_event = {
        **event,
        "event_id": unique_id("conflict-event"),
        "excerpt": "Payment terms: net 60 days.",
    }

    second = send_event(client, token, conflicting_event)
    assert second.status_code == 409


def test_withdrawal_then_stale_update_does_not_restore_document(
    client, credentials, unique_id
):
    token = credentials["alder_feed"]
    reader_token = credentials["alder_operations"]

    document_id = unique_id("withdraw-doc")
    supplier = unique_id("Withdraw Supplier")

    first = upsert_event(
        unique_id("withdraw-event"),
        document_id,
        3,
        supplier,
        30,
    )
    first_response = send_event(client, token, first)
    assert first_response.status_code == 200
    assert first_response.json()["status"] == "applied"

    withdrawal = {
        "event_id": unique_id("withdraw-event"),
        "document_id": document_id,
        "revision": 5,
        "operation": "withdraw",
    }
    withdrawal_response = send_event(client, token, withdrawal)
    assert withdrawal_response.status_code == 200
    assert withdrawal_response.json()["status"] == "applied"

    stale_update = upsert_event(
        unique_id("withdraw-event"),
        document_id,
        4,
        supplier,
        45,
    )
    stale_response = send_event(client, token, stale_update)
    assert stale_response.status_code == 200
    assert stale_response.json()["status"] == "stale"

    answer = client.post(
        "/answers",
        json={
            "question": "What are the payment terms?",
            "supplier": supplier,
        },
        headers={"Authorization": f"Bearer {reader_token}"},
    )

    assert answer.status_code == 200
    assert answer.json()["status"] == "insufficient_evidence"

    # A genuinely higher revision is allowed to restore the document.
    restored = upsert_event(
        unique_id("withdraw-event"),
        document_id,
        6,
        supplier,
        60,
    )
    restored_response = send_event(client, token, restored)

    assert restored_response.status_code == 200
    assert restored_response.json()["status"] == "applied"

    restored_answer = client.post(
        "/answers",
        json={
            "question": "What are the payment terms?",
            "supplier": supplier,
        },
        headers={"Authorization": f"Bearer {reader_token}"},
    )

    assert restored_answer.status_code == 200
    assert restored_answer.json()["status"] == "answered"
    assert restored_answer.json()["net_days"] == 60


def test_concurrent_revisions_keep_highest_revision(
    credentials, unique_id
):
    token = credentials["alder_feed"]
    reader_token = credentials["alder_operations"]

    document_id = unique_id("concurrency-doc")
    supplier = unique_id("Concurrency Supplier")

    def submit_revision(revision):
        event = upsert_event(
            unique_id(f"concurrency-event-{revision}"),
            document_id,
            revision,
            supplier,
            revision + 10,
        )

        # Each worker gets its own HTTP client and database session.
        with TestClient(app) as worker_client:
            response = send_event(worker_client, token, event)

        return revision, response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=10) as executor:
        results = list(executor.map(submit_revision, range(1, 11)))

    for revision, status_code, body in results:
        assert status_code == 200, (
            f"Revision {revision} failed: {body}"
        )
        assert body["status"] in {"applied", "stale"}

    with TestClient(app) as reader_client:
        answer = reader_client.post(
            "/answers",
            json={
                "question": "What are the payment terms?",
                "supplier": supplier,
            },
            headers={"Authorization": f"Bearer {reader_token}"},
        )

    assert answer.status_code == 200
    assert answer.json()["status"] == "answered"
    assert answer.json()["net_days"] == 20
