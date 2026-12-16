"""The supplied events.jsonl, replayed in file order, and the answers it yields."""
import pytest

from tests.conftest import FIXTURE, ask, current_state, post_event
from scripts.replay import replay

EXPECTED = [
    # line, feed, event_id, http, status
    (1, "alder_feed", "evt-001", 200, "applied"),
    (2, "birch_feed", "evt-001", 200, "applied"),            # same id, other company
    (3, "alder_feed", "evt-002", 200, "applied"),            # rev 3 (finance)
    (4, "alder_feed", "evt-003", 200, "stale"),              # rev 2 arrives late
    (5, "alder_feed", "evt-002", 200, "retry"),              # exact resend
    (6, "alder_feed", "evt-004", 200, "duplicate_revision"), # new id, same rev 2
    (7, "alder_feed", "evt-005", 200, "applied"),
    (8, "alder_feed", "evt-006", 200, "applied"),            # withdraw at rev 4
    (9, "alder_feed", "evt-007", 200, "stale"),              # rev 3 after withdrawal
    (10, "alder_feed", "evt-008", 200, "applied"),
    (11, "alder_feed", "evt-009", 200, "applied"),
    (12, "alder_feed", "evt-010", 409, "revision_conflict"), # rev 2, different terms
]


def test_replay_statuses_in_file_order(fixture_replay):
    got = [(r["line"], r["feed"], r["event_id"], r["http"], r["status"]) for r in fixture_replay]
    assert got == EXPECTED


def test_final_state_after_replay(fixture_replay):
    assert current_state("Alder", "terms-01") == {
        "revision": 3, "operation": "upsert", "withdrawn": False,
        "supplier": "Kite Bearings", "visibility": "finance",
    }
    assert current_state("Birch", "terms-01")["revision"] == 1
    withdrawn = current_state("Alder", "terms-03")
    assert withdrawn["revision"] == 4 and withdrawn["withdrawn"] is True


def test_second_replay_is_all_retries_and_continues_past_409(client, credentials, fixture_replay):
    lines = FIXTURE.read_text().splitlines()
    rows = replay(lines, lambda e, t: post_event(client, t, e), credentials)
    assert [r["status"] for r in rows[:11]] == ["retry"] * 11
    assert (rows[11]["http"], rows[11]["status"]) == (409, "revision_conflict")
    assert current_state("Alder", "terms-01")["revision"] == 3


@pytest.mark.parametrize(
    "reader, supplier, status, days, cited",
    [
        # Ops cannot see terms-01's latest (finance) rev 3, and must NOT fall
        # back to rev 1/2. Only terms-02 is evidence.
        ("alder_operations", "Kite Bearings", "answered", 30, [("terms-02", 1)]),
        # Finance sees terms-01 rev 3 (45) and terms-02 (30): disagreement.
        ("alder_finance", "Kite Bearings", "conflicting_evidence", None, [("terms-01", 3), ("terms-02", 1)]),
        # Same supplier name + document id in Birch: only Birch data.
        ("birch_operations", "Kite Bearings", "answered", 90, [("terms-01", 1)]),
        ("birch_finance", "Kite Bearings", "answered", 90, [("terms-01", 1)]),
        # Withdrawn at rev 4; the late rev 3 must not resurrect it.
        ("alder_finance", "Finch Metals", "insufficient_evidence", None, []),
        # Mentions "10 days" but has no supporting line.
        ("alder_finance", "Cedar Components", "insufficient_evidence", None, []),
        ("alder_finance", "Wren Plastics", "answered", 75, [("terms-05", 2)]),
        ("alder_operations", "Wren Plastics", "insufficient_evidence", None, []),
        ("birch_finance", "Wren Plastics", "insufficient_evidence", None, []),
    ],
)
def test_answers_after_replay(client, credentials, fixture_replay, reader, supplier, status, days, cited):
    r = ask(client, credentials[reader], supplier)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == status
    assert body["net_days"] == days
    assert [(c["document_id"], c["revision"]) for c in body["citations"]] == cited


def test_citation_is_the_exact_source_line(client, credentials, fixture_replay):
    body = ask(client, credentials["alder_finance"], "Kite Bearings").json()
    lines = {c["document_id"]: c["line"] for c in body["citations"]}
    assert lines == {
        "terms-01": "Payment terms: net 45 days.",
        "terms-02": "Payment terms: net 30 days.",
    }


def test_restricted_and_absent_supplier_look_identical(client, credentials, fixture_replay):
    token = credentials["alder_operations"]
    restricted = ask(client, token, "Wren Plastics")
    absent = ask(client, token, "No Such Supplier")
    assert restricted.status_code == absent.status_code == 200
    a, b = restricted.json(), absent.json()
    a.pop("supplier"), b.pop("supplier")
    assert a == b
    assert "75" not in restricted.text and "Wren authorised" not in restricted.text


def test_supplier_and_question_normalisation(client, credentials, fixture_replay):
    r = ask(client, credentials["alder_operations"], "  kite BEARINGS ", "  what ARE the payment terms?\n")
    assert r.json()["status"] == "answered"
    assert r.json()["net_days"] == 30


def test_partial_supplier_name_does_not_match(client, credentials, fixture_replay):
    assert ask(client, credentials["alder_finance"], "Kite").json()["status"] == "insufficient_evidence"


def test_out_of_scope_question_is_422(client, credentials, fixture_replay):
    r = ask(client, credentials["alder_finance"], "Kite Bearings", "Who is the account manager?")
    assert r.status_code == 422
    assert r.json()["detail"]["status"] == "unsupported_question"
