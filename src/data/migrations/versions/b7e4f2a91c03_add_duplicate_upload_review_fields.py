"""add_duplicate_upload_review_fields

Revision ID: b7e4f2a91c03
Revises: f3a8c1d92e47
Create Date: 2026-06-26 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b7e4f2a91c03"
down_revision: str | Sequence[str] | None = "f3a8c1d92e47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "review_queue",
        sa.Column("batch_file_id", sa.Uuid(), nullable=True),
        schema="ar",
    )
    op.add_column(
        "review_queue",
        sa.Column(
            "proposed_invoice_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        schema="ar",
    )
    op.add_column(
        "review_queue",
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        schema="ar",
    )
    op.add_column(
        "review_queue",
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        schema="ar",
    )
    op.add_column(
        "review_queue",
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        schema="ar",
    )
    op.create_foreign_key(
        "fk_review_queue_batch_file_id",
        "review_queue",
        "invoice_upload_files",
        ["batch_file_id"],
        ["id"],
        source_schema="ar",
        referent_schema="ar",
    )

    op.add_column(
        "invoice_upload_batches",
        sa.Column(
            "pending_review_count", sa.Integer(), server_default="0", nullable=False
        ),
        schema="ar",
    )


def downgrade() -> None:
    op.drop_column("invoice_upload_batches", "pending_review_count", schema="ar")
    op.drop_constraint(
        "fk_review_queue_batch_file_id",
        "review_queue",
        schema="ar",
        type_="foreignkey",
    )
    op.drop_column("review_queue", "resolution_notes", schema="ar")
    op.drop_column("review_queue", "resolved_at", schema="ar")
    op.drop_column("review_queue", "resolved_by", schema="ar")
    op.drop_column("review_queue", "proposed_invoice_json", schema="ar")
    op.drop_column("review_queue", "batch_file_id", schema="ar")
