import logging
import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import get_reader_credential
from app.db.database import get_db
from app.models import Document, ReaderCredential
from app.schemas.answers import AnswerRequest


router = APIRouter()
log = logging.getLogger("synq.answers")

SUPPORTED_QUESTION = "what are the payment terms?"

# A supporting line must be exactly this, on its own line.
PAYMENT_TERMS_LINE = re.compile(r"Payment terms: net ([1-9][0-9]*) days\.")

VISIBLE_TO = {
    "finance": ("operations", "finance"),
    "operations": ("operations",),
}


def extract_terms(excerpt: str) -> list[tuple[str, int]]:
    """Return (exact_line, net_days) for every supporting line."""
    found = []
    for line in excerpt.splitlines():
        match = PAYMENT_TERMS_LINE.fullmatch(line)
        if match:
            found.append((line, int(match.group(1))))
    return found


@router.post("/answers")
def get_payment_terms(
    request: AnswerRequest,
    credential: ReaderCredential = Depends(get_reader_credential),
    db: Session = Depends(get_db),
):
    if request.question.strip().lower() != SUPPORTED_QUESTION:
        raise HTTPException(
            status_code=422,
            detail={
                "status": "unsupported_question",
                "supported_questions": ["What are the payment terms?"],
            },
        )

    supplier = request.supplier.strip()
    if not supplier:
        raise HTTPException(status_code=422, detail="supplier must not be blank")

    # `documents` holds exactly one row per document: its highest revision.
    # Filtering that row (not the history) is what guarantees there is no
    # fallback to an older revision when the latest one is withdrawn or
    # not visible to this role.
    documents = db.scalars(
        select(Document)
        .where(
            Document.company_id == credential.company_id,
            Document.withdrawn.is_(False),
            Document.visibility.in_(VISIBLE_TO[credential.role]),
            func.lower(func.btrim(Document.supplier, " \t\r\n")) == func.lower(supplier),
        )
        .order_by(Document.document_id)
    ).all()

    citations = []
    for doc in documents:
        for line, days in extract_terms(doc.excerpt):
            citations.append(
                {
                    "document_id": doc.document_id,
                    "revision": doc.revision,
                    "line": line,
                    "net_days": days,
                }
            )

    values = {c["net_days"] for c in citations}
    if not citations:
        # Same shape for "unknown supplier" and "only restricted evidence",
        # so a reader cannot probe for documents they cannot see.
        status, net_days, citations = "insufficient_evidence", None, []
    elif len(values) > 1:
        status, net_days = "conflicting_evidence", None
    else:
        status, net_days = "answered", values.pop()

    log.info(
        "answer company=%s role=%s status=%s citations=%d",
        credential.company_id,
        credential.role,
        status,
        len(citations),
    )
    return {
        "status": status,
        "supplier": supplier,
        "question": "What are the payment terms?",
        "net_days": net_days,
        "citations": citations,
    }
