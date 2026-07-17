from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from src.data.models.postgres.goods_receipt_note import GoodsReceiptNote
from src.data.models.postgres.grn_upload_batch import GrnUploadBatch
from src.data.models.postgres.grn_upload_file import GrnUploadFile
from src.data.repositories.session_mixin import SessionMixin


class GrnBatchRepository(SessionMixin):
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, batch_id: UUID) -> GrnUploadBatch | None:
        result = await self.db.execute(
            select(GrnUploadBatch)
            .options(joinedload(GrnUploadBatch.files))
            .where(GrnUploadBatch.id == batch_id)
        )
        return result.unique().scalar_one_or_none()

    async def create_batch(
        self,
        *,
        file_name: str,
        total_files: int,
        uploaded_by: UUID,
    ) -> GrnUploadBatch:
        batch = GrnUploadBatch(
            file_name=file_name,
            total_files=total_files,
            uploaded_by=uploaded_by,
            status="UPLOADED",
        )
        self.db.add(batch)
        await self.db.flush()
        return batch

    async def update_batch(self, batch: GrnUploadBatch) -> GrnUploadBatch:
        await self.db.flush()
        return batch

    async def create_batch_file(
        self, batch_id: UUID, file_name: str
    ) -> GrnUploadFile:
        file = GrnUploadFile(
            batch_id=batch_id,
            file_name=file_name,
            status="UPLOADED",
        )
        self.db.add(file)
        await self.db.flush()
        return file

    async def get_batch_file(self, file_id: UUID) -> GrnUploadFile | None:
        result = await self.db.execute(
            select(GrnUploadFile).where(GrnUploadFile.id == file_id)
        )
        return result.scalar_one_or_none()

    async def update_batch_file_status(
        self,
        file_id: UUID,
        status: str,
        error_message: str | None = None,
    ) -> GrnUploadFile | None:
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
    ) -> GrnUploadFile | None:
        file = await self.get_batch_file(file_id)
        if file:
            file.source_file_path = source_file_path
            await self.db.flush()
        return file

    async def get_batch_files(self, batch_id: UUID) -> list[GrnUploadFile]:
        result = await self.db.execute(
            select(GrnUploadFile).where(GrnUploadFile.batch_id == batch_id)
        )
        return list(result.scalars().all())

    async def get_batch_grns(self, batch_id: UUID) -> list[GoodsReceiptNote]:
        result = await self.db.execute(
            select(GoodsReceiptNote)
            .options(selectinload(GoodsReceiptNote.items))
            .where(
                GoodsReceiptNote.batch_id == batch_id,
                GoodsReceiptNote.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())
