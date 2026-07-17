from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from src.data.models.postgres.purchase_order import PurchaseOrder
from src.data.models.postgres.purchase_order_upload_batch import (
    PurchaseOrderUploadBatch,
)
from src.data.models.postgres.purchase_order_upload_file import (
    PurchaseOrderUploadFile,
)
from src.data.repositories.session_mixin import SessionMixin


class PurchaseOrderBatchRepository(SessionMixin):
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, batch_id: UUID) -> PurchaseOrderUploadBatch | None:
        result = await self.db.execute(
            select(PurchaseOrderUploadBatch)
            .options(joinedload(PurchaseOrderUploadBatch.files))
            .where(PurchaseOrderUploadBatch.id == batch_id)
        )
        return result.unique().scalar_one_or_none()

    async def create_batch(
        self,
        *,
        file_name: str,
        total_files: int,
        uploaded_by: UUID,
    ) -> PurchaseOrderUploadBatch:
        batch = PurchaseOrderUploadBatch(
            file_name=file_name,
            total_files=total_files,
            uploaded_by=uploaded_by,
            status="UPLOADED",
        )
        self.db.add(batch)
        await self.db.flush()
        return batch

    async def update_batch(
        self, batch: PurchaseOrderUploadBatch
    ) -> PurchaseOrderUploadBatch:
        await self.db.flush()
        return batch

    async def create_batch_file(
        self, batch_id: UUID, file_name: str
    ) -> PurchaseOrderUploadFile:
        file = PurchaseOrderUploadFile(
            batch_id=batch_id,
            file_name=file_name,
            status="UPLOADED",
        )
        self.db.add(file)
        await self.db.flush()
        return file

    async def get_batch_file(self, file_id: UUID) -> PurchaseOrderUploadFile | None:
        result = await self.db.execute(
            select(PurchaseOrderUploadFile).where(
                PurchaseOrderUploadFile.id == file_id
            )
        )
        return result.scalar_one_or_none()

    async def update_batch_file_status(
        self,
        file_id: UUID,
        status: str,
        error_message: str | None = None,
    ) -> PurchaseOrderUploadFile | None:
        file = await self.get_batch_file(file_id)
        if file:
            file.status = status
            file.error_message = error_message
            await self.db.flush()
        return file

    async def update_batch_file_source_path(
        self,
        file_id: UUID,
        source_file_path: str,
    ) -> PurchaseOrderUploadFile | None:
        file = await self.get_batch_file(file_id)
        if file:
            file.source_file_path = source_file_path
            await self.db.flush()
        return file

    async def get_batch_files(self, batch_id: UUID) -> list[PurchaseOrderUploadFile]:
        result = await self.db.execute(
            select(PurchaseOrderUploadFile).where(
                PurchaseOrderUploadFile.batch_id == batch_id
            )
        )
        return list(result.scalars().all())

    async def get_batch_purchase_orders(self, batch_id: UUID) -> list[PurchaseOrder]:
        result = await self.db.execute(
            select(PurchaseOrder)
            .options(joinedload(PurchaseOrder.customer))
            .where(
                PurchaseOrder.batch_id == batch_id,
                PurchaseOrder.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())
