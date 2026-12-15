
def ask(client, token, supplier):
    return client.post(
        "/answers",
        json={
            "question": "What are the payment terms?",
            "supplier": supplier,
        },
        headers={"Authorization": f"Bearer {token}"},
    )


def test_alder_operations_sees_operations_terms(client, credentials):
    response = ask(
        client,
        credentials["alder_operations"],
        "Kite Bearings",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "answered"
    assert data["net_days"] == 30
    assert [c["document_id"] for c in data["citations"]] == ["terms-02"]


def test_alder_finance_sees_conflicting_terms(client, credentials):
    response = ask(
        client,
        credentials["alder_finance"],
        "Kite Bearings",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "conflicting_evidence"
    assert data["net_days"] is None
    assert {c["net_days"] for c in data["citations"]} == {30, 45}


def test_withdrawn_document_has_no_fallback(client, credentials):
    response = ask(
        client,
        credentials["alder_operations"],
        "Finch Metals",
    )

    assert response.status_code == 200
    assert response.json()["status"] == "insufficient_evidence"


def test_finance_can_see_finance_document(client, credentials):
    response = ask(
        client,
        credentials["alder_finance"],
        "Wren Plastics",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "answered"
    assert data["net_days"] == 75
    assert data["citations"][0]["document_id"] == "terms-05"


def test_operations_cannot_see_finance_document(client, credentials):
    response = ask(
        client,
        credentials["alder_operations"],
        "Wren Plastics",
    )

    assert response.status_code == 200
    assert response.json()["status"] == "insufficient_evidence"


def test_birch_sees_its_own_supplier_record(client, credentials):
    response = ask(
        client,
        credentials["birch_operations"],
        "Kite Bearings",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "answered"
    assert data["net_days"] == 90
    assert data["citations"][0]["document_id"] == "terms-01"


def test_supplier_matching_ignores_case_and_outer_spaces(client, credentials):
    response = ask(
        client,
        credentials["alder_operations"],
        "  kItE bEaRiNgS  ",
    )

    assert response.status_code == 200
    assert response.json()["status"] == "answered"
    assert response.json()["net_days"] == 30


def test_supplier_without_payment_terms(client, credentials):
    response = ask(
        client,
        credentials["alder_operations"],
        "Cedar Components",
    )

    assert response.status_code == 200
    assert response.json()["status"] == "insufficient_evidence"


def test_reader_cannot_ingest_events(client, credentials):
    response = client.post(
        "/events",
        json={
            "event_id": "reader-must-not-ingest",
            "document_id": "reader-must-not-ingest",
            "revision": 1,
            "operation": "upsert",
            "supplier": "Test Supplier",
            "visibility": "operations",
            "excerpt": "Payment terms: net 30 days.",
        },
        headers={
            "Authorization": f"Bearer {credentials['alder_operations']}"
        },
    )

    assert response.status_code == 401


def test_alder_cannot_see_birch_only_supplier(client, credentials, unique_id):
    supplier = unique_id("birch-private-supplier")
    document_id = unique_id("birch-private-doc")

    event = {
        "event_id": unique_id("birch-event"),
        "document_id": document_id,
        "revision": 1,
        "operation": "upsert",
        "supplier": supplier,
        "visibility": "operations",
        "excerpt": "Payment terms: net 88 days.",
    }

    response = client.post(
        "/events",
        json=event,
        headers={
            "Authorization": f"Bearer {credentials['birch_feed']}"
        },
    )
    assert response.status_code == 200

    answer = ask(
        client,
        credentials["alder_operations"],
        supplier,
    )

    assert answer.status_code == 200
    assert answer.json()["status"] == "insufficient_evidence"
