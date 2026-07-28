"""create_purchase_order_tables

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-07-16 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "purchase_order_upload_batches",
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
        "purchase_order_upload_files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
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
            ["ar.purchase_order_upload_batches.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )
    op.create_index(
        op.f("ix_ar_purchase_order_upload_files_batch_id"),
        "purchase_order_upload_files",
        ["batch_id"],
        unique=False,
        schema="ar",
    )

    op.create_table(
        "purchase_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("po_number", sa.String(length=100), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("po_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(length=10), nullable=False),
        sa.Column("subtotal_amount", sa.Numeric(precision=15, scale=2), nullable=False),
        sa.Column("tax_amount", sa.Numeric(precision=15, scale=2), nullable=False),
        sa.Column("total_amount", sa.Numeric(precision=15, scale=2), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=True),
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
            ["ar.purchase_order_upload_batches.id"],
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["ar.customers.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )
    op.create_index(
        "uq_purchase_orders_customer_po_number_active",
        "purchase_orders",
        ["customer_id", "po_number"],
        unique=True,
        schema="ar",
        postgresql_where=sa.text("is_deleted IS NOT TRUE"),
    )
    op.create_index(
        op.f("ix_ar_purchase_orders_customer_id"),
        "purchase_orders",
        ["customer_id"],
        unique=False,
        schema="ar",
    )
    op.create_index(
        op.f("ix_ar_purchase_orders_po_number"),
        "purchase_orders",
        ["po_number"],
        unique=False,
        schema="ar",
    )

    op.create_table(
        "purchase_order_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("po_id", sa.Uuid(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=15, scale=2), nullable=False),
        sa.Column("amount", sa.Numeric(precision=15, scale=2), nullable=False),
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
            ["po_id"],
            ["ar.purchase_orders.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="ar",
    )
    op.create_index(
        op.f("ix_ar_purchase_order_items_po_id"),
        "purchase_order_items",
        ["po_id"],
        unique=False,
        schema="ar",
    )

    op.add_column(
        "invoices",
        sa.Column("po_number", sa.String(length=100), nullable=True),
        schema="ar",
    )
    op.add_column(
        "invoices",
        sa.Column("po_id", sa.Uuid(), nullable=True),
        schema="ar",
    )
    op.create_foreign_key(
        "fk_invoices_po_id_purchase_orders",
        "invoices",
        "purchase_orders",
        ["po_id"],
        ["id"],
        source_schema="ar",
        referent_schema="ar",
    )
    op.create_index(
        op.f("ix_ar_invoices_customer_id_po_number"),
        "invoices",
        ["customer_id", "po_number"],
        unique=False,
        schema="ar",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_ar_invoices_customer_id_po_number"),
        table_name="invoices",
        schema="ar",
    )
    op.drop_constraint(
        "fk_invoices_po_id_purchase_orders",
        "invoices",
        schema="ar",
        type_="foreignkey",
    )
    op.drop_column("invoices", "po_id", schema="ar")
    op.drop_column("invoices", "po_number", schema="ar")

    op.drop_index(
        op.f("ix_ar_purchase_order_items_po_id"),
        table_name="purchase_order_items",
        schema="ar",
    )
    op.drop_table("purchase_order_items", schema="ar")

    op.drop_index(
        op.f("ix_ar_purchase_orders_po_number"),
        table_name="purchase_orders",
        schema="ar",
    )
    op.drop_index(
        op.f("ix_ar_purchase_orders_customer_id"),
        table_name="purchase_orders",
        schema="ar",
    )
    op.drop_index(
        "uq_purchase_orders_customer_po_number_active",
        table_name="purchase_orders",
        schema="ar",
    )
    op.drop_table("purchase_orders", schema="ar")

    op.drop_index(
        op.f("ix_ar_purchase_order_upload_files_batch_id"),
        table_name="purchase_order_upload_files",
        schema="ar",
    )
    op.drop_table("purchase_order_upload_files", schema="ar")
    op.drop_table("purchase_order_upload_batches", schema="ar")
