from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from src.data.models.postgres.document_upload_session import (
    DocumentUploadFile,
    DocumentUploadSession,
)


class DocumentUploadRepository:
    """Repository for document upload session and per-file persistence."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_session(
        self,
        *,
        source_file_name: str,
        uploaded_by: UUID,
        status: str = "CLASSIFYING",
    ) -> DocumentUploadSession:
        session = DocumentUploadSession(
            source_file_name=source_file_name,
            uploaded_by=uploaded_by,
            status=status,
        )
        self.db.add(session)
        await self.db.flush()
        return session

    async def create_file(
        self,
        *,
        session_id: UUID,
        file_name: str,
        file_data: bytes,
        status: str = "PENDING_CONFIRMATION",
    ) -> DocumentUploadFile:
        file = DocumentUploadFile(
            session_id=session_id,
            file_name=file_name,
            file_data=file_data,
            status=status,
        )
        self.db.add(file)
        await self.db.flush()
        return file

    async def get_session_by_id(self, session_id: UUID) -> DocumentUploadSession | None:
        result = await self.db.execute(
            select(DocumentUploadSession)
            .options(joinedload(DocumentUploadSession.files))
            .where(DocumentUploadSession.id == session_id)
        )
        return result.unique().scalar_one_or_none()

    async def get_file_by_id(self, file_id: UUID) -> DocumentUploadFile | None:
        result = await self.db.execute(
            select(DocumentUploadFile).where(DocumentUploadFile.id == file_id)
        )
        return result.scalar_one_or_none()

    async def update_session(
        self, session: DocumentUploadSession
    ) -> DocumentUploadSession:
        await self.db.flush()
        return session

    async def update_file(self, file: DocumentUploadFile) -> DocumentUploadFile:
        await self.db.flush()
        return file
