from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.data.clients.postgres_client import AR_SCHEMA, Base


class PurchaseOrderUploadFile(Base):
    __tablename__ = "purchase_order_upload_files"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    batch_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{AR_SCHEMA}.purchase_order_upload_batches.id"), nullable=False
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="UPLOADED", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    batch = relationship("PurchaseOrderUploadBatch", back_populates="files")
