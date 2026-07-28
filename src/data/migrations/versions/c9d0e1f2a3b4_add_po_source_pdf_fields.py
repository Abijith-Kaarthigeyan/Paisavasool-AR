"""add_po_source_pdf_fields

Revision ID: c9d0e1f2a3b4
Revises: b2c3d4e5f6a7
Create Date: 2026-07-17 10:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9d0e1f2a3b4"
down_revision: str | Sequence[str] | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "purchase_orders",
        sa.Column("source_file_path", sa.String(length=512), nullable=True),
        schema="ar",
    )
    op.add_column(
        "purchase_orders",
        sa.Column("source_file_name", sa.String(length=255), nullable=True),
        schema="ar",
    )
    op.add_column(
        "purchase_order_upload_files",
        sa.Column("source_file_path", sa.String(length=512), nullable=True),
        schema="ar",
    )


def downgrade() -> None:
    op.drop_column("purchase_order_upload_files", "source_file_path", schema="ar")
    op.drop_column("purchase_orders", "source_file_name", schema="ar")
    op.drop_column("purchase_orders", "source_file_path", schema="ar")
