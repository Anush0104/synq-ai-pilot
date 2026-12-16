"""ingest timestamps and supplier lookup index

Expand-only migration: adds a nullable-with-default column and an index.
The previous release keeps working against this schema, so the app can be
rolled back without rolling the database back (no ingested rows are lost).

Revision ID: b7d1c2e4a901
Revises: fabe8f6858c4
Create Date: 2026-12-16 12:00:00
"""
from typing import Sequence, Union

from alembic import op


revision: str = "b7d1c2e4a901"
down_revision: Union[str, Sequence[str], None] = "fabe8f6858c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE ingested_events
            ADD COLUMN received_at timestamptz NOT NULL DEFAULT now();
        ALTER TABLE document_revisions
            ADD COLUMN received_at timestamptz NOT NULL DEFAULT now();
        CREATE INDEX ix_documents_company_supplier_norm
            ON documents (company_id, lower(btrim(supplier, E' \\t\\r\\n')));
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_documents_company_supplier_norm;
        ALTER TABLE document_revisions DROP COLUMN IF EXISTS received_at;
        ALTER TABLE ingested_events DROP COLUMN IF EXISTS received_at;
        """
    )
