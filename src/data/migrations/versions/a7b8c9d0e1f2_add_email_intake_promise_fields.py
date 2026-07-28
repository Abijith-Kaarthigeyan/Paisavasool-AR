"""add_email_intake_promise_fields

Revision ID: a7b8c9d0e1f2
Revises: f4a5b6c7d8e9
Create Date: 2026-07-20 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7b8c9d0e1f2"
down_revision: str | Sequence[str] | None = "f4a5b6c7d8e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "email_intakes",
        sa.Column("payment_promise_id", sa.Uuid(), nullable=True),
        schema="ar",
    )
    op.add_column(
        "email_intakes",
        sa.Column(
            "extraction",
            postgresql.JSON(astext_type=sa.Text()),
            nullable=True,
        ),
        schema="ar",
    )


def downgrade() -> None:
    op.drop_column("email_intakes", "extraction", schema="ar")
    op.drop_column("email_intakes", "payment_promise_id", schema="ar")
