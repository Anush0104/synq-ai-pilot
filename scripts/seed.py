
import json
import secrets
from pathlib import Path

from app.core.security import hash_token
from app.db.database import SessionLocal
from app.models import Company, FeedCredential, ReaderCredential


OUTPUT_FILE = Path(".local_credentials.json")


def generate_token():
    return secrets.token_urlsafe(32)


def seed():
    with SessionLocal() as db:
        # Prevent accidental duplicate initialization.
        if (
            db.query(Company).count()
            or db.query(FeedCredential).count()
            or db.query(ReaderCredential).count()
        ):
            raise RuntimeError(
                "Database already contains seed records. "
                "Refusing to generate replacement credentials."
            )

        credentials = {}

        companies = {}

        for company_name in ["Alder", "Birch"]:
            company = Company(name=company_name)
            db.add(company)
            db.flush()
            companies[company_name] = company

        # One feed token per company.
        for company_name in ["Alder", "Birch"]:
            token = generate_token()
            feed_name = f"{company_name.lower()}_feed"

            db.add(
                FeedCredential(
                    feed_name=feed_name,
                    token_hash=hash_token(token),
                    company_id=companies[company_name].id,
                    role="feed",
                )
            )

            credentials[feed_name] = token

        # Two reader tokens per company.
        for company_name in ["Alder", "Birch"]:
            for role in ["finance", "operations"]:
                token = generate_token()

                db.add(
                    ReaderCredential(
                        token_hash=hash_token(token),
                        company_id=companies[company_name].id,
                        role=role,
                    )
                )

                credentials[f"{company_name.lower()}_{role}"] = token

        db.commit()

    # Keep raw tokens locally; never put this file in Git.
    OUTPUT_FILE.write_text(
        json.dumps(credentials, indent=2),
        encoding="utf-8",
    )

    print("Seed completed successfully.")
    print("Created companies: Alder, Birch")
    print("Created feed credentials: 2")
    print("Created reader credentials: 4")
    print(f"Local credentials saved to: {OUTPUT_FILE}")


if __name__ == "__main__":
    seed()
