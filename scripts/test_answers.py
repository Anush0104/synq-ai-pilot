
import json
from pathlib import Path

import httpx


API_URL = "http://127.0.0.1:8000/answers"

credentials = json.loads(
    Path(".local_credentials.json").read_text(encoding="utf-8")
)


def ask(reader, supplier, expected_status, expected_days=None):
    response = httpx.post(
        API_URL,
        json={
            "question": "What are the payment terms?",
            "supplier": supplier,
        },
        headers={
            "Authorization": f"Bearer {credentials[reader]}"
        },
        timeout=30,
    )

    data = response.json()

    assert response.status_code == 200, (
        f"{reader} / {supplier}: HTTP {response.status_code}: {data}"
    )

    assert data["status"] == expected_status, (
        f"Expected {expected_status}, got {data}"
    )

    if expected_days is not None:
        assert data["net_days"] == expected_days, (
            f"Expected {expected_days} days, got {data}"
        )

    print(
        f"PASS: {reader} | {supplier} | "
        f"{data['status']} | net_days={data['net_days']}"
    )

    return data


def main():
    # Alder Operations: only its operations-visible document.
    result = ask(
        "alder_operations",
        "Kite Bearings",
        "answered",
        30,
    )
    assert [c["document_id"] for c in result["citations"]] == ["terms-02"]

    # Alder Finance: sees both latest documents, which disagree.
    result = ask(
        "alder_finance",
        "Kite Bearings",
        "conflicting_evidence",
    )
    assert {
        c["net_days"] for c in result["citations"]
    } == {30, 45}

    # Withdrawal must prevent fallback to Finch's older revision.
    ask(
        "alder_operations",
        "Finch Metals",
        "insufficient_evidence",
    )

    # Finance can see Wren's Finance-only document.
    result = ask(
        "alder_finance",
        "Wren Plastics",
        "answered",
        75,
    )
    assert result["citations"][0]["document_id"] == "terms-05"

    # Operations cannot see Wren's Finance-only document.
    ask(
        "alder_operations",
        "Wren Plastics",
        "insufficient_evidence",
    )

    # Birch must see its own Kite Bearings record.
    result = ask(
        "birch_operations",
        "Kite Bearings",
        "answered",
        90,
    )
    assert result["citations"][0]["document_id"] == "terms-01"

    # No valid payment-terms line.
    ask(
        "alder_operations",
        "Cedar Components",
        "insufficient_evidence",
    )

    # Supplier matching should ignore case and outer whitespace.
    ask(
        "alder_operations",
        "  kItE bEaRiNgS  ",
        "answered",
        30,
    )

    print("\nAll answer integration tests passed.")


if __name__ == "__main__":
    main()
