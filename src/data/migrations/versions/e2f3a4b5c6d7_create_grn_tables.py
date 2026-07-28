"""create_grn_tables

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-07-17 15:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e2f3a4b5c6d7"
down_revision: str | Sequence[str] | None = "d1e2f3a4b5c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "grn_upload_batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("total_files", sa.Integer(), nullable=False),
        sa.Column("processed_files", sa.Integer(), nullable=False),
        sa.Column("success_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("pending_review_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=False),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )

    op.create_table(
        "grn_upload_files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("source_file_path", sa.String(length=512), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["ar.grn_upload_batches.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )
    op.create_index(
        op.f("ix_ar_grn_upload_files_batch_id"),
        "grn_upload_files",
        ["batch_id"],
        unique=False,
        schema="ar",
    )

    op.create_table(
        "goods_receipt_notes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("grn_number", sa.String(length=100), nullable=False),
        sa.Column("grn_date", sa.Date(), nullable=False),
        sa.Column("po_number", sa.String(length=100), nullable=True),
        sa.Column("po_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=True),
        sa.Column("source_file_path", sa.String(length=512), nullable=True),
        sa.Column("source_file_name", sa.String(length=255), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.Uuid(), nullable=True),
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
            ["batch_id"],
            ["ar.grn_upload_batches.id"],
        ),
        sa.ForeignKeyConstraint(
            ["po_id"],
            ["ar.purchase_orders.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )
    op.create_index(
        "uq_goods_receipt_notes_grn_number_active",
        "goods_receipt_notes",
        ["grn_number"],
        unique=True,
        schema="ar",
        postgresql_where=sa.text("is_deleted IS NOT TRUE"),
    )
    op.create_index(
        op.f("ix_ar_goods_receipt_notes_grn_number"),
        "goods_receipt_notes",
        ["grn_number"],
        unique=False,
        schema="ar",
    )
    op.create_index(
        op.f("ix_ar_goods_receipt_notes_po_number"),
        "goods_receipt_notes",
        ["po_number"],
        unique=False,
        schema="ar",
    )
    op.create_index(
        op.f("ix_ar_goods_receipt_notes_po_id"),
        "goods_receipt_notes",
        ["po_id"],
        unique=False,
        schema="ar",
    )

    op.create_table(
        "goods_receipt_note_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("grn_id", sa.Uuid(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["grn_id"],
            ["ar.goods_receipt_notes.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )
    op.create_index(
        op.f("ix_ar_goods_receipt_note_items_grn_id"),
        "goods_receipt_note_items",
        ["grn_id"],
        unique=False,
        schema="ar",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_ar_goods_receipt_note_items_grn_id"),
        table_name="goods_receipt_note_items",
        schema="ar",
    )
    op.drop_table("goods_receipt_note_items", schema="ar")

    op.drop_index(
        op.f("ix_ar_goods_receipt_notes_po_id"),
        table_name="goods_receipt_notes",
        schema="ar",
    )
    op.drop_index(
        op.f("ix_ar_goods_receipt_notes_po_number"),
        table_name="goods_receipt_notes",
        schema="ar",
    )
    op.drop_index(
        op.f("ix_ar_goods_receipt_notes_grn_number"),
        table_name="goods_receipt_notes",
        schema="ar",
    )
    op.drop_index(
        "uq_goods_receipt_notes_grn_number_active",
        table_name="goods_receipt_notes",
        schema="ar",
    )
    op.drop_table("goods_receipt_notes", schema="ar")

    op.drop_index(
        op.f("ix_ar_grn_upload_files_batch_id"),
        table_name="grn_upload_files",
        schema="ar",
    )
    op.drop_table("grn_upload_files", schema="ar")
    op.drop_table("grn_upload_batches", schema="ar")
