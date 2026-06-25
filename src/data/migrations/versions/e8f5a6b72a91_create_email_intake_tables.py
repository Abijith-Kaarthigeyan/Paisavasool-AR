"""create_email_intake_tables

Revision ID: e8f5a6b72a91
Revises: d0cb2e390791
Create Date: 2026-06-24 02:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8f5a6b72a91"
down_revision: str | Sequence[str] | None = "d0cb2e390791"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Create the email_intakes table under the 'ar' schema
    op.create_table(
        "email_intakes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.String(length=255), nullable=False),
        sa.Column("customer_email", sa.String(length=255), nullable=False),
        sa.Column("email_subject", sa.String(length=255), nullable=True),
        sa.Column("email_body", sa.Text(), nullable=True),
        sa.Column("raw_content", sa.Text(), nullable=True),
        sa.Column("classification", sa.String(length=50), nullable=True),
        sa.Column("confidence", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("reasoning", sa.JSON(), nullable=True),
        sa.Column("routing_status", sa.String(length=50), nullable=False),
        sa.Column("dispute_case_id", sa.Uuid(), nullable=True),
        sa.Column("payment_upload_id", sa.Uuid(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )
    op.create_index(
        op.f("ix_ar_email_intakes_message_id"),
        "email_intakes",
        ["message_id"],
        unique=True,
        schema="ar",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_ar_email_intakes_message_id"),
        table_name="email_intakes",
        schema="ar",
    )
    op.drop_table("email_intakes", schema="ar")
