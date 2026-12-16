
from datetime import datetime

from sqlalchemy import (
    DateTime,
    func,
    String,
    Integer,
    Text,
    Boolean,
    ForeignKey,
    UniqueConstraint,
    Index,
    CheckConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False
    )


class FeedCredential(Base):
    __tablename__ = "feed_credentials"

    id: Mapped[int] = mapped_column(primary_key=True)
    feed_name: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False
    )
    token_hash: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False
    )
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)


class ReaderCredential(Base):
    __tablename__ = "reader_credentials"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False
    )
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "role IN ('finance', 'operations')",
            name="ck_reader_valid_role",
        ),
    )


class Document(Base):
    """Current state of each document within a company."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    operation: Mapped[str] = mapped_column(String(20), nullable=False)
    supplier: Mapped[str | None] = mapped_column(String(200))
    visibility: Mapped[str | None] = mapped_column(String(20))
    excerpt: Mapped[str | None] = mapped_column(Text)
    withdrawn: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "document_id",
            name="uq_document_company_document",
        ),
        Index(
            "ix_documents_company_supplier",
            "company_id",
            "supplier",
        ),
        # ix_documents_company_supplier_norm (expression index) is created
        # in migration b7d1c2e4a901 and excluded from autogenerate in
        # migrations/env.py, which cannot compare expression indexes.
        CheckConstraint(
            """
            (
                operation = 'upsert'
                AND withdrawn = FALSE
                AND supplier IS NOT NULL
                AND visibility IS NOT NULL
                AND excerpt IS NOT NULL
            )
            OR
            (
                operation = 'withdraw'
                AND withdrawn = TRUE
                AND supplier IS NULL
                AND visibility IS NULL
                AND excerpt IS NULL
            )
            """,
            name="ck_document_operation_consistency",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_document_positive_revision",
        ),
        CheckConstraint(
            "operation IN ('upsert', 'withdraw')",
            name="ck_document_valid_operation",
        ),
        CheckConstraint(
            "visibility IS NULL OR visibility IN ('operations', 'finance')",
            name="ck_document_valid_visibility",
        ),
    )


class DocumentRevision(Base):
    """History of accepted document revisions."""

    __tablename__ = "document_revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    operation: Mapped[str] = mapped_column(String(20), nullable=False)
    supplier: Mapped[str | None] = mapped_column(String(200))
    visibility: Mapped[str | None] = mapped_column(String(20))
    excerpt: Mapped[str | None] = mapped_column(Text)

    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "document_id",
            "revision",
            name="uq_revision_company_document_revision",
        ),
        CheckConstraint(
            """
            (
                operation = 'upsert'
                AND supplier IS NOT NULL
                AND visibility IS NOT NULL
                AND excerpt IS NOT NULL
            )
            OR
            (
                operation = 'withdraw'
                AND supplier IS NULL
                AND visibility IS NULL
                AND excerpt IS NULL
            )
            """,
            name="ck_revision_operation_consistency",
        ),
        CheckConstraint(
            "revision > 0",
            name="ck_revision_positive_revision",
        ),
        CheckConstraint(
            "operation IN ('upsert', 'withdraw')",
            name="ck_revision_valid_operation",
        ),
        CheckConstraint(
            "visibility IS NULL OR visibility IN ('operations', 'finance')",
            name="ck_revision_valid_visibility",
        ),
    )


class IngestedEvent(Base):
    """Records event IDs for retry and conflict detection."""

    __tablename__ = "ingested_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id"), nullable=False
    )
    event_id: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)

    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "event_id",
            name="uq_event_company_event",
        ),
    )
