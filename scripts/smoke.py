"""Smoke check a running deployment.

1. GET /ready  -> proves the app reaches its database (Neon) and the schema
   is at the expected migration.
2. POST /answers as a reader -> proves a real read of document state.

Prints statuses and counts only, never tokens or excerpts.

    python -m scripts.smoke --url https://<your-app> [--credentials FILE] [--reader alder_operations]
"""
import argparse
import json
import os
import sys
from pathlib import Path

import httpx


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.environ.get("SYNQ_API_URL", "http://127.0.0.1:8000"))
    parser.add_argument(
        "--credentials",
        default=os.environ.get("SYNQ_CREDENTIALS_FILE", ".local_credentials.json"),
    )
    parser.add_argument("--reader", default="alder_operations")
    parser.add_argument("--supplier", default="Kite Bearings")
    args = parser.parse_args()

    with httpx.Client(base_url=args.url, timeout=30.0) as client:
        ready = client.get("/ready")
        print(f"GET /ready -> {ready.status_code} {ready.json()}")
        if ready.status_code != 200:
            return 1

        token = json.loads(Path(args.credentials).read_text())[args.reader]
        answer = client.post(
            "/answers",
            json={"supplier": args.supplier, "question": "What are the payment terms?"},
            headers={"Authorization": f"Bearer {token}"},
        )
        body = answer.json()
        print(
            f"POST /answers as {args.reader} -> {answer.status_code} "
            f"status={body.get('status')} net_days={body.get('net_days')} "
            f"citations={len(body.get('citations', []))}"
        )
        return 0 if answer.status_code == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
