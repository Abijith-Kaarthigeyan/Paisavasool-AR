from datetime import datetime
from uuid import UUID

from sqlalchemy import String, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.payment_upload import PaymentUpload
from src.data.repositories.session_mixin import SessionMixin


class PaymentUploadRepository(SessionMixin):
    """Repository class for managing database operations on the PaymentUpload entity."""

    def __init__(self, db: AsyncSession):
        """Initializes the repository with a database session.

        Args:
            db: The SQLAlchemy AsyncSession.
        """
        self.db = db

    async def get_by_id(self, upload_id: UUID) -> PaymentUpload | None:
        """Retrieves a payment upload record by its ID, ignoring soft-deleted records.

        Args:
            upload_id: The UUID of the payment upload.

        Returns:
            The PaymentUpload object or None if not found.
        """
        result = await self.db.execute(
            select(PaymentUpload).where(
                PaymentUpload.id == upload_id,
                PaymentUpload.is_deleted.is_(False),
            )
        )
        return result.scalar_one_or_none()

    async def create_payment_upload(
        self,
        *,
        file_name: str,
        raw_text: str,
        uploaded_by: UUID,
    ) -> PaymentUpload:
        """Creates a new payment upload record in UPLOADED status.

        Args:
            file_name: Name of the uploaded file.
            raw_text: Extracted plain text content.
            uploaded_by: ID of the user uploading the file.

        Returns:
            The created PaymentUpload entity.
        """
        payment_upload = PaymentUpload(
            file_name=file_name,
            raw_text=raw_text,
            uploaded_by=uploaded_by,
            status="UPLOADED",
        )
        self.db.add(payment_upload)
        await self.db.flush()
        return payment_upload

    async def list_all(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        status: str | None = None,
        search: str | None = None,
        uploaded_by: UUID | None = None,
    ) -> list[PaymentUpload]:
        """Lists payment upload records with optional filters."""
        query = select(PaymentUpload).where(PaymentUpload.is_deleted.is_(False))

        if status:
            query = query.where(PaymentUpload.status == status)
        if uploaded_by:
            query = query.where(PaymentUpload.uploaded_by == uploaded_by)
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.where(
                or_(
                    PaymentUpload.file_name.ilike(term),
                    cast(PaymentUpload.uploaded_by, String).ilike(term),
                )
            )

        query = (
            query.order_by(PaymentUpload.created_at.desc()).limit(limit).offset(offset)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_distinct_uploaders(self) -> list[str]:
        """Returns distinct uploader IDs for filter dropdowns."""
        result = await self.db.execute(
            select(PaymentUpload.uploaded_by)
            .where(PaymentUpload.is_deleted.is_(False))
            .distinct()
            .order_by(PaymentUpload.uploaded_by)
        )
        return [str(row[0]) for row in result.all() if row[0]]

    async def get_by_file_name(self, file_name: str) -> PaymentUpload | None:
        """Retrieves a payment upload record by its file name, ignoring soft-deleted records.

        Args:
            file_name: The file name of the payment upload.

        Returns:
            The PaymentUpload object or None if not found.
        """
        result = await self.db.execute(
            select(PaymentUpload).where(
                PaymentUpload.file_name == file_name,
                PaymentUpload.is_deleted.is_(False),
            )
        )
        return result.scalar_one_or_none()

    async def update_payment_upload(
        self, payment_upload: PaymentUpload
    ) -> PaymentUpload:
        """Updates an existing payment upload record.

        Args:
            payment_upload: The updated PaymentUpload entity.

        Returns:
            The updated PaymentUpload entity.
        """
        await self.db.flush()
        return payment_upload

    async def list_stuck_processing(self, cutoff_time: datetime) -> list[PaymentUpload]:
        """Lists processing uploads that started before the cutoff time."""
        result = await self.db.execute(
            select(PaymentUpload).where(
                PaymentUpload.status == "PROCESSING",
                PaymentUpload.processing_started_at <= cutoff_time,
                PaymentUpload.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())
