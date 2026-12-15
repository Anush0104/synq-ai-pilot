
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_feed_credential
from app.db.database import get_db
from app.models import (
    Company,
    Document,
    DocumentRevision,
    IngestedEvent,
    FeedCredential,
)
from app.schemas.events import EventPayload


router = APIRouter()


@router.post("/events")
def ingest_event(
    event: EventPayload,
    credential: FeedCredential = Depends(get_feed_credential),
    db: Session = Depends(get_db),
):
    try:
        # Serialize events for this company. This prevents concurrent
        # requests from racing over event IDs and document revisions.
        company = db.scalar(
            select(Company)
            .where(Company.id == credential.company_id)
            .with_for_update()
        )

        if company is None:
            raise HTTPException(
                status_code=401,
                detail="Invalid feed credentials",
            )

        payload = event.model_dump(
            mode="json",
            exclude_unset=True,

)

        # 1. Check whether this event ID was already received.
        existing_event = db.scalar(
            select(IngestedEvent).where(
                IngestedEvent.company_id == credential.company_id,
                IngestedEvent.event_id == event.event_id,
            )
        )

        if existing_event:
            if existing_event.payload != payload:
                raise HTTPException(
                    status_code=409,
                    detail="Event ID already exists with different content",
                )

            db.commit()

            return {
                "status": "retry",
                "event_id": event.event_id,
            }

        # 2. Check whether this document revision already exists.
        existing_revision = db.scalar(
            select(DocumentRevision).where(
                DocumentRevision.company_id == credential.company_id,
                DocumentRevision.document_id == event.document_id,
                DocumentRevision.revision == event.revision,
            )
        )

        if existing_revision:
            same_content = (
                existing_revision.operation == event.operation
                and existing_revision.supplier == event.supplier
                and existing_revision.visibility == event.visibility
                and existing_revision.excerpt == event.excerpt
            )

            if not same_content:
                raise HTTPException(
                    status_code=409,
                    detail="Document revision already exists with different content",
                )

            db.add(
                IngestedEvent(
                    company_id=credential.company_id,
                    event_id=event.event_id,
                    payload=payload,
                    status="duplicate_revision",
                )
            )

            db.commit()

            return {
                "status": "duplicate_revision",
                "event_id": event.event_id,
            }

        # 3. Find the current document state.
        document = db.scalar(
            select(Document).where(
                Document.company_id == credential.company_id,
                Document.document_id == event.document_id,
            )
        )

        # 4. Record every new revision, including stale revisions.
        db.add(
            DocumentRevision(
                company_id=credential.company_id,
                document_id=event.document_id,
                revision=event.revision,
                operation=event.operation,
                supplier=event.supplier,
                visibility=event.visibility,
                excerpt=event.excerpt,
            )
        )

        if document is not None and event.revision < document.revision:
            result_status = "stale"

        else:
            withdrawn = event.operation == "withdraw"

            if document is None:
                document = Document(
                    company_id=credential.company_id,
                    document_id=event.document_id,
                    revision=event.revision,
                    operation=event.operation,
                    supplier=event.supplier,
                    visibility=event.visibility,
                    excerpt=event.excerpt,
                    withdrawn=withdrawn,
                )
                db.add(document)

            else:
                document.revision = event.revision
                document.operation = event.operation
                document.supplier = event.supplier
                document.visibility = event.visibility
                document.excerpt = event.excerpt
                document.withdrawn = withdrawn

            result_status = "applied"

        # 5. Record the event and document changes atomically.
        db.add(
            IngestedEvent(
                company_id=credential.company_id,
                event_id=event.event_id,
                payload=payload,
                status=result_status,
            )
        )

        db.commit()

        return {
            "status": result_status,
            "event_id": event.event_id,
            "document_id": event.document_id,
            "revision": event.revision,
        }

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise
