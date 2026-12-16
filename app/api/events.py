import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_feed_credential
from app.db.database import get_db
from app.models import (
    Company,
    Document,
    DocumentRevision,
    FeedCredential,
    IngestedEvent,
)
from app.schemas.events import EventPayload


router = APIRouter()
log = logging.getLogger("synq.events")

BUSINESS_FIELDS = ("operation", "supplier", "visibility", "excerpt")


def _conflict(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={"status": "conflict", "code": code, "message": message},
    )


@router.post("/events")
def ingest_event(
    event: EventPayload,
    credential: FeedCredential = Depends(get_feed_credential),
    db: Session = Depends(get_db),
):
    """Record one feed event and update document state in ONE transaction.

    Order of checks (all inside the same transaction):
      1. lock the company row -> serialises ingestion per company
      2. event_id seen before?   same payload -> retry, else 409
      3. (document, revision) seen before?
                                 same business fields -> duplicate_revision
                                 else 409 (even if that revision is stale)
      4. new revision: record it; apply only if higher than current
    """
    company_id = credential.company_id

    # Canonical payload used for retry comparison. Pydantic normalises the
    # JSON, so key order in the request does not matter.
    payload = event.model_dump(mode="json", exclude_unset=True)

    try:
        # (1) Transaction-scoped row lock. Released on commit/rollback, so
        # it does not depend on session state and is safe behind
        # PgBouncer transaction pooling. Two concurrent requests for the
        # same company run one after the other; the second sees the
        # first one's committed rows.
        db.execute(
            select(Company.id).where(Company.id == company_id).with_for_update()
        )

        # (2) Retry detection by event_id, scoped to the company.
        existing_event = db.scalar(
            select(IngestedEvent).where(
                IngestedEvent.company_id == company_id,
                IngestedEvent.event_id == event.event_id,
            )
        )
        if existing_event is not None:
            if existing_event.payload != payload:
                raise _conflict(
                    "event_id_reused",
                    "event_id was already used with different contents",
                )
            db.rollback()  # nothing to write; release the lock
            return _result("retry", event, original=existing_event.status)

        # (3) Same document + revision under a new event_id.
        existing_revision = db.scalar(
            select(DocumentRevision).where(
                DocumentRevision.company_id == company_id,
                DocumentRevision.document_id == event.document_id,
                DocumentRevision.revision == event.revision,
            )
        )
        if existing_revision is not None:
            same = all(
                getattr(existing_revision, f) == getattr(event, f)
                for f in BUSINESS_FIELDS
            )
            if not same:
                raise _conflict(
                    "revision_conflict",
                    "document revision already exists with different "
                    "business fields",
                )
            status = "duplicate_revision"

        else:
            # (4) A brand new revision. Always keep it in history, so a
            # later conflicting copy of a stale revision is still caught.
            db.add(
                DocumentRevision(
                    company_id=company_id,
                    document_id=event.document_id,
                    revision=event.revision,
                    operation=event.operation,
                    supplier=event.supplier,
                    visibility=event.visibility,
                    excerpt=event.excerpt,
                )
            )

            current = db.scalar(
                select(Document).where(
                    Document.company_id == company_id,
                    Document.document_id == event.document_id,
                )
            )

            if current is not None and event.revision < current.revision:
                # Older than current state (including a withdrawal
                # marker): record only, never touch current state.
                status = "stale"
            else:
                withdrawn = event.operation == "withdraw"
                if current is None:
                    current = Document(
                        company_id=company_id, document_id=event.document_id
                    )
                    db.add(current)
                current.revision = event.revision
                current.operation = event.operation
                current.supplier = event.supplier
                current.visibility = event.visibility
                current.excerpt = event.excerpt
                # A withdrawal keeps the row as a tombstone at its
                # revision, so delayed older upserts stay "stale".
                current.withdrawn = withdrawn
                status = "applied"

        db.add(
            IngestedEvent(
                company_id=company_id,
                event_id=event.event_id,
                payload=payload,
                status=status,
            )
        )
        db.commit()

    except HTTPException:
        db.rollback()
        log.info(
            "event rejected company=%s event_id=%s status=409",
            company_id,
            event.event_id,
        )
        raise
    except Exception:
        # Nothing was committed, so the caller can retry the same event.
        db.rollback()
        log.exception(
            "event failed company=%s event_id=%s", company_id, event.event_id
        )
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "message": "temporary failure; nothing was recorded, "
                "retry the same event",
            },
        )

    log.info(
        "event company=%s event_id=%s document_id=%s revision=%s status=%s",
        company_id,
        event.event_id,
        event.document_id,
        event.revision,
        status,
    )
    return _result(status, event)


def _result(status: str, event: EventPayload, original: str | None = None):
    body = {
        "status": status,
        "event_id": event.event_id,
        "document_id": event.document_id,
        "revision": event.revision,
    }
    if original is not None:
        body["original_status"] = original
    return body
