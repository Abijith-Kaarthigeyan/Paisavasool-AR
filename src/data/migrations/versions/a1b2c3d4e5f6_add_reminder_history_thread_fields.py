"""add_reminder_history_thread_fields

Revision ID: a1b2c3d4e5f6
Revises: c4d8e1f03a52
Create Date: 2026-06-27 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "c4d8e1f03a52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "reminder_history",
        sa.Column("gmail_message_id", sa.String(length=255), nullable=True),
        schema="ar",
    )
    op.add_column(
        "reminder_history",
        sa.Column("gmail_thread_id", sa.String(length=255), nullable=True),
        schema="ar",
    )
    op.add_column(
        "reminder_history",
        sa.Column("rfc_message_id", sa.String(length=512), nullable=True),
        schema="ar",
    )


def downgrade() -> None:
    op.drop_column("reminder_history", "rfc_message_id", schema="ar")
    op.drop_column("reminder_history", "gmail_thread_id", schema="ar")
    op.drop_column("reminder_history", "gmail_message_id", schema="ar")
