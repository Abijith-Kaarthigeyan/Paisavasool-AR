"""cleanup_stuck_duplicate_po_batch

Rejects the stuck PO upload batch that failed while inserting into invoice
review_queue (DUPLICATE_PO FK violation), and clears leftover source path
metadata. Safe no-op when the batch is already finalized or missing.

Revision ID: d1e2f3a4b5c6
Revises: c9d0e1f2a3b4
Create Date: 2026-07-17 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d1e2f3a4b5c6"
down_revision: str | Sequence[str] | None = "c9d0e1f2a3b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Production batch from 2026-07-17 logs (Purchase_Order_PO-OR-882402.pdf).
_STUCK_BATCH_ID = "969e37c3-ea0d-40fb-9ddb-4841c5de9ab0"
_STUCK_FILE_ID = "7028b155-dc51-4575-8420-8817596ebea6"
_LIKELY_PO_NUMBER = "PO-OR-882402"


def upgrade() -> None:
    conn = op.get_bind()

    existing_po_id = conn.execute(
        sa.text(
            """
            SELECT id
            FROM ar.purchase_orders
            WHERE po_number = :po_number
              AND is_deleted = false
            ORDER BY created_at ASC
            LIMIT 1
            """
        ),
        {"po_number": _LIKELY_PO_NUMBER},
    ).scalar()

    if existing_po_id:
        conn.execute(
            sa.text(
                """
                UPDATE ar.purchase_order_upload_files
                SET
                  status = 'FAILED',
                  error_message = CAST(
                    json_build_object(
                      'reason', 'DUPLICATE_PO',
                      'existing_po_id', CAST(:existing_po_id AS text),
                      'raw_text', ''
                    ) AS text
                  ),
                  source_file_path = NULL
                WHERE id = :file_id
                  AND batch_id = :batch_id
                """
            ),
            {
                "file_id": _STUCK_FILE_ID,
                "batch_id": _STUCK_BATCH_ID,
                "existing_po_id": str(existing_po_id),
            },
        )
    else:
        conn.execute(
            sa.text(
                """
                UPDATE ar.purchase_order_upload_files
                SET
                  status = 'FAILED',
                  error_message = '{"reason":"DUPLICATE_PO","raw_text":""}',
                  source_file_path = NULL
                WHERE id = :file_id
                  AND batch_id = :batch_id
                """
            ),
            {"file_id": _STUCK_FILE_ID, "batch_id": _STUCK_BATCH_ID},
        )

    conn.execute(
        sa.text(
            """
            UPDATE ar.purchase_order_upload_batches
            SET
              status = 'FAILED',
              processed_files = total_files,
              success_count = 0,
              failed_count = total_files,
              pending_review_count = 0,
              completed_at = COALESCE(completed_at, NOW())
            WHERE id = :batch_id
              AND status IN ('UPLOADED', 'PROCESSING')
            """
        ),
        {"batch_id": _STUCK_BATCH_ID},
    )


def downgrade() -> None:
    # Data cleanup is intentionally not reversible.
    pass
