
import json
from pathlib import Path

import httpx


FIXTURE_FILE = Path("events.jsonl")
CREDENTIAL_FILE = Path(".local_credentials.json")
API_URL = "http://127.0.0.1:8000/events"


def main():
    if not FIXTURE_FILE.exists():
        raise FileNotFoundError("events.jsonl was not found")

    if not CREDENTIAL_FILE.exists():
        raise FileNotFoundError(".local_credentials.json was not found")

    credentials = json.loads(
        CREDENTIAL_FILE.read_text(encoding="utf-8")
    )

    success_count = 0
    error_count = 0

    with httpx.Client(timeout=30.0) as client:
        with FIXTURE_FILE.open(encoding="utf-8") as fixture:
            for line_number, line in enumerate(fixture, start=1):
                if not line.strip():
                    continue

                record = json.loads(line)
                feed_name = record["feed"]
                event = record["event"]

                token = credentials.get(feed_name)

                if not token:
                    print(
                        f"Line {line_number}: missing credential "
                        f"for {feed_name}"
                    )
                    error_count += 1
                    continue

                try:
                    response = client.post(
                        API_URL,
                        json=event,
                        headers={
                            "Authorization": f"Bearer {token}"
                        },
                    )

                    try:
                        result = response.json()
                    except ValueError:
                        result = response.text

                    print(
                        f"Line {line_number}: "
                        f"{feed_name} | "
                        f"{event['event_id']} | "
                        f"HTTP {response.status_code} | "
                        f"{result}"
                    )

                    if response.is_success:
                        success_count += 1
                    else:
                        error_count += 1

                except httpx.HTTPError as exc:
                    print(
                        f"Line {line_number}: request failed: {exc}"
                    )
                    error_count += 1

    print("\nReplay finished.")
    print(f"Successful HTTP responses: {success_count}")
    print(f"HTTP/request errors: {error_count}")


if __name__ == "__main__":
    main()
