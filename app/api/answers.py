
import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import get_reader_credential
from app.db.database import get_db
from app.models import DocumentRevision, ReaderCredential
from app.schemas.answers import AnswerRequest


router = APIRouter()

PAYMENT_TERMS_PATTERN = re.compile(
    r"^Payment terms: net ([1-9][0-9]*) days\.$"
)


@router.post("/answers")
def get_payment_terms(
    request: AnswerRequest,
    credential: ReaderCredential = Depends(get_reader_credential),
    db: Session = Depends(get_db),
):
    # Only support the exact requested question.
    if request.question.strip().casefold() != "what are the payment terms?".casefold():
        raise HTTPException(
            status_code=400,
            detail="Unsupported question",
        )

    supplier = request.supplier.strip()

    if not supplier:
        raise HTTPException(
            status_code=422,
            detail="Supplier must not be empty",
        )

    # Find the highest revision of EVERY document in this company.
    # Do not filter by supplier, visibility, or operation here.
    latest_revisions = (
        select(
            DocumentRevision.company_id,
            DocumentRevision.document_id,
            func.max(DocumentRevision.revision).label("latest_revision"),
        )
        .where(
            DocumentRevision.company_id == credential.company_id
        )
        .group_by(
            DocumentRevision.company_id,
            DocumentRevision.document_id,
        )
        .subquery()
    )

    # Join the document history to its latest revision.
    statement = (
        select(DocumentRevision)
        .join(
            latest_revisions,
            (
                (DocumentRevision.company_id == latest_revisions.c.company_id)
                & (DocumentRevision.document_id == latest_revisions.c.document_id)
                & (DocumentRevision.revision == latest_revisions.c.latest_revision)
            ),
        )
        .where(
            DocumentRevision.company_id == credential.company_id,
            func.lower(func.trim(DocumentRevision.supplier))
            == supplier.casefold(),
        )
    )

    # Apply visibility only AFTER selecting the latest revision.
    if credential.role == "operations":
        statement = statement.where(
            DocumentRevision.visibility == "operations"
        )

    # Withdrawn latest revisions cannot provide evidence.
    statement = statement.where(
        DocumentRevision.operation == "upsert"
    )

    documents = db.scalars(statement).all()

    citations = []

    for document in documents:
        if not document.excerpt:
            continue

        for line in document.excerpt.splitlines():
            match = PAYMENT_TERMS_PATTERN.fullmatch(line.strip())

            if match:
                citations.append(
                    {
                        "document_id": document.document_id,
                        "revision": document.revision,
                        "line": line.strip(),
                        "net_days": int(match.group(1)),
                    }
                )

    # No evidence: same response for absent suppliers and
    # suppliers whose latest evidence is inaccessible.
    if not citations:
        return {
            "status": "insufficient_evidence",
            "supplier": supplier,
            "net_days": None,
            "citations": [],
        }

    distinct_values = {
        citation["net_days"] for citation in citations
    }

    # Conflicting evidence: never select an arbitrary value.
    if len(distinct_values) > 1:
        return {
            "status": "conflicting_evidence",
            "supplier": supplier,
            "net_days": None,
            "citations": citations,
        }

    # All supporting documents agree.
    return {
        "status": "answered",
        "supplier": supplier,
        "net_days": next(iter(distinct_values)),
        "citations": citations,
    }
