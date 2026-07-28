"""add_email_thread_fields

Revision ID: f3a8c1d92e47
Revises: f1a2b3c4d5e6
Create Date: 2026-06-26 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a8c1d92e47"
down_revision: str | Sequence[str] | None = "f1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "email_intakes",
        sa.Column("gmail_thread_id", sa.String(length=255), nullable=True),
        schema="ar",
    )
    op.add_column(
        "email_intakes",
        sa.Column("rfc_message_id", sa.String(length=512), nullable=True),
        schema="ar",
    )
    op.add_column(
        "email_intakes",
        sa.Column("in_reply_to", sa.String(length=512), nullable=True),
        schema="ar",
    )
    op.add_column(
        "email_intakes",
        sa.Column("email_references", sa.Text(), nullable=True),
        schema="ar",
    )
    op.create_index(
        "ix_ar_email_intakes_gmail_thread_id",
        "email_intakes",
        ["gmail_thread_id"],
        unique=False,
        schema="ar",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ar_email_intakes_gmail_thread_id",
        table_name="email_intakes",
        schema="ar",
    )
    op.drop_column("email_intakes", "email_references", schema="ar")
    op.drop_column("email_intakes", "in_reply_to", schema="ar")
    op.drop_column("email_intakes", "rfc_message_id", schema="ar")
    op.drop_column("email_intakes", "gmail_thread_id", schema="ar")
