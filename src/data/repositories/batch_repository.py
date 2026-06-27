from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_extraction_result import InvoiceExtractionResult
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.models.postgres.invoice_upload_file import InvoiceUploadFile
from src.data.repositories.session_mixin import SessionMixin


class BatchRepository(SessionMixin):
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, batch_id: UUID) -> InvoiceUploadBatch | None:
        result = await self.db.execute(
            select(InvoiceUploadBatch)
            .options(joinedload(InvoiceUploadBatch.files))
            .where(InvoiceUploadBatch.id == batch_id)
        )
        return result.unique().scalar_one_or_none()

    async def create_batch(
        self,
        *,
        file_name: str,
        total_files: int,
        uploaded_by: UUID,
    ) -> InvoiceUploadBatch:
        batch = InvoiceUploadBatch(
            file_name=file_name,
            total_files=total_files,
            uploaded_by=uploaded_by,
            status="UPLOADED",
        )
        self.db.add(batch)
        await self.db.flush()
        return batch

    async def update_batch(self, batch: InvoiceUploadBatch) -> InvoiceUploadBatch:
        await self.db.flush()
        return batch

    async def create_batch_file(
        self, batch_id: UUID, file_name: str
    ) -> InvoiceUploadFile:
        file = InvoiceUploadFile(
            batch_id=batch_id,
            file_name=file_name,
            status="UPLOADED",
        )
        self.db.add(file)
        await self.db.flush()
        return file

    async def get_batch_file(self, file_id: UUID) -> InvoiceUploadFile | None:
        result = await self.db.execute(
            select(InvoiceUploadFile).where(InvoiceUploadFile.id == file_id)
        )
        return result.scalar_one_or_none()

    async def update_batch_file_status(
        self,
        file_id: UUID,
        status: str,
        error_message: str | None = None,
    ) -> InvoiceUploadFile | None:
        file = await self.get_batch_file(file_id)
        if file:
            file.status = status
            file.error_message = error_message
            await self.db.flush()
        return file

    async def get_batch_files(self, batch_id: UUID) -> list[InvoiceUploadFile]:
        result = await self.db.execute(
            select(InvoiceUploadFile).where(InvoiceUploadFile.batch_id == batch_id)
        )
        return list(result.scalars().all())

    async def get_batch_invoices(self, batch_id: UUID) -> list[Invoice]:
        result = await self.db.execute(
            select(Invoice)
            .options(joinedload(Invoice.customer))
            .where(Invoice.batch_id == batch_id, Invoice.is_deleted.is_(False))
        )
        return list(result.scalars().all())

    async def create_extraction_result(
        self,
        *,
        batch_id: UUID,
        invoice_id: UUID | None,
        raw_text: str,
        extracted_json: dict,
        confidence: float | None = None,
        processing_time_ms: int,
    ) -> InvoiceExtractionResult:
        result = InvoiceExtractionResult(
            batch_id=batch_id,
            invoice_id=invoice_id,
            raw_text=raw_text,
            extracted_json=extracted_json,
            confidence=confidence,
            processing_time_ms=processing_time_ms,
        )
        self.db.add(result)
        await self.db.flush()
        return result
