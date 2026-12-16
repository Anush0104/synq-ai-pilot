"""Replay events.jsonl against POST /events, one line per request, in order.

Each line is {"feed": <label>, "event": {...}}. Only `event` is sent, using
the bearer token for that feed label. Expected errors (the final Alder 409)
are reported and the replay continues.

    python -m scripts.replay [--url http://127.0.0.1:8000] [--file events.jsonl]
                             [--credentials .local_credentials.json]
"""
import argparse
import json
import os
from pathlib import Path
from typing import Callable


def replay(lines, post: Callable[[dict, str], tuple[int, dict]], tokens: dict):
    """Send each fixture line; return a list of result rows."""
    rows = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        record = json.loads(line)
        feed, event = record["feed"], record["event"]
        code, body = post(event, tokens[feed])
        status = body.get("status") if isinstance(body, dict) else None
        if status is None and isinstance(body, dict):
            detail = body.get("detail")
            status = detail.get("code") if isinstance(detail, dict) else "error"
        rows.append(
            {
                "line": number,
                "feed": feed,
                "event_id": event.get("event_id"),
                "document_id": event.get("document_id"),
                "revision": event.get("revision"),
                "http": code,
                "status": status,
            }
        )
    return rows


def main() -> None:
    import httpx

    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.environ.get("SYNQ_API_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--file", default="events.jsonl")
    parser.add_argument(
        "--credentials",
        default=os.environ.get("SYNQ_CREDENTIALS_FILE", ".local_credentials.json"),
    )
    args = parser.parse_args()

    tokens = json.loads(Path(args.credentials).read_text(encoding="utf-8"))

    with httpx.Client(base_url=args.url, timeout=30.0) as client:

        def post(event, token):
            r = client.post(
                "/events", json=event, headers={"Authorization": f"Bearer {token}"}
            )
            try:
                return r.status_code, r.json()
            except ValueError:
                return r.status_code, {"status": "non_json"}

        lines = Path(args.file).read_text(encoding="utf-8").splitlines()
        rows = replay(lines, post, tokens)

    print(f"{'line':>4}  {'feed':<11} {'event_id':<8} {'doc':<9} {'rev':>3}  http  status")
    for r in rows:
        print(
            f"{r['line']:>4}  {r['feed']:<11} {r['event_id']:<8} "
            f"{r['document_id']:<9} {r['revision']:>3}  {r['http']:<4}  {r['status']}"
        )
    ok = sum(1 for r in rows if 200 <= r["http"] < 300)
    print(f"\n{ok} succeeded, {len(rows) - ok} rejected (the last Alder line is an expected 409)")


if __name__ == "__main__":
    main()
