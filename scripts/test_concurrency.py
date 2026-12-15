import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import httpx

credentials = json.loads(Path(".local_credentials.json").read_text())
token = credentials["alder_feed"]

url = "http://127.0.0.1:8000/events"
headers = {"Authorization": f"Bearer {token}"}

document_id = "concurrency-test-doc"

def send_event(revision):
    event = {
        "event_id": f"concurrency-event-{revision}",
        "document_id": document_id,
        "revision": revision,
        "operation": "upsert",
        "supplier": "Concurrency Test Supplier",
        "visibility": "operations",
        "excerpt": f"Payment terms: net {revision + 10} days."
    }

    with httpx.Client(timeout=30) as client:
        response = client.post(url, json=event, headers=headers)

    return revision, response.status_code, response.json()

# Send revisions 1 through 10 simultaneously.
with ThreadPoolExecutor(max_workers=10) as executor:
    results = list(executor.map(send_event, range(1, 11)))

for revision, status_code, body in sorted(results):
    print(f"Revision {revision}: HTTP {status_code}, {body['status']}")
    assert status_code == 200, body

# Check the final state through the answer endpoint.
answer_url = "http://127.0.0.1:8000/answers"
reader_headers = {
    "Authorization": f"Bearer {credentials['alder_operations']}"
}

response = httpx.post(
    answer_url,
    json={
        "question": "What are the payment terms?",
        "supplier": "Concurrency Test Supplier"
    },
    headers=reader_headers,
    timeout=30,
)

assert response.status_code == 200, response.text
data = response.json()

assert data["status"] == "answered", data
assert data["net_days"] == 20, data

print("\nPASS: All concurrent requests succeeded.")
print("PASS: Highest revision (10) remained current.")
print("PASS: Final payment terms = net 20 days.")
