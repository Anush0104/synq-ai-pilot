"""Create the two pilot companies and six demo credentials.

Tokens are generated here, only their SHA-256 hashes go to the database,
and the raw tokens are written to a local file with 0600 permissions
(default .local_credentials.json, git- and docker-ignored). Nothing secret
is printed.

    python -m scripts.seed [--out PATH]
"""
import argparse
import json
import os
import secrets
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.security import hash_token
from app.models import Company, FeedCredential, ReaderCredential

COMPANIES = ["Alder", "Birch"]
READER_ROLES = ["operations", "finance"]


def create_demo_credentials(db: Session) -> dict[str, str]:
    """Insert companies + credentials; return {label: raw_token}.

    Labels: alder_feed, birch_feed, alder_operations, alder_finance,
    birch_operations, birch_finance. Feed labels match events.jsonl.
    """
    if db.query(Company).count():
        raise RuntimeError(
            "Database already seeded; refusing to create replacement credentials."
        )

    tokens: dict[str, str] = {}
    for name in COMPANIES:
        company = Company(name=name)
        db.add(company)
        db.flush()

        label = f"{name.lower()}_feed"
        tokens[label] = secrets.token_urlsafe(32)
        db.add(
            FeedCredential(
                feed_name=label,
                token_hash=hash_token(tokens[label]),
                company_id=company.id,
                role="feed",
            )
        )
        for role in READER_ROLES:
            label = f"{name.lower()}_{role}"
            tokens[label] = secrets.token_urlsafe(32)
            db.add(
                ReaderCredential(
                    token_hash=hash_token(tokens[label]),
                    company_id=company.id,
                    role=role,
                )
            )
    db.commit()
    return tokens


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out",
        default=os.environ.get("SYNQ_CREDENTIALS_FILE", ".local_credentials.json"),
    )
    args = parser.parse_args()

    from app.db.database import SessionLocal

    with SessionLocal() as db:
        tokens = create_demo_credentials(db)

    out = Path(args.out)
    out.write_text(json.dumps(tokens, indent=2), encoding="utf-8")
    os.chmod(out, 0o600)
    print(f"Seeded companies {COMPANIES}; {len(tokens)} credentials written to {out}")


if __name__ == "__main__":
    main()
