"""create_document_upload_sessions

Revision ID: c4d8e1f03a52
Revises: b7e4f2a91c03
Create Date: 2026-06-26 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4d8e1f03a52"
down_revision: str | Sequence[str] | None = "b7e4f2a91c03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "document_upload_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_file_name", sa.String(length=255), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )

    op.create_table(
        "document_upload_files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("file_data", sa.LargeBinary(), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("predicted_type", sa.String(length=50), nullable=True),
        sa.Column("confirmed_type", sa.String(length=50), nullable=True),
        sa.Column("confidence", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("reasoning", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("target_type", sa.String(length=50), nullable=True),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["ar.document_upload_sessions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )
    op.create_index(
        op.f("ix_ar_document_upload_files_session_id"),
        "document_upload_files",
        ["session_id"],
        unique=False,
        schema="ar",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_ar_document_upload_files_session_id"),
        table_name="document_upload_files",
        schema="ar",
    )
    op.drop_table("document_upload_files", schema="ar")
    op.drop_table("document_upload_sessions", schema="ar")
