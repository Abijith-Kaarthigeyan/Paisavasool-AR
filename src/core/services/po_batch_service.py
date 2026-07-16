import io
import json
import zipfile
from datetime import UTC, datetime
from uuid import UUID

from src.control.agents.po_extraction_agent import PoUploadState, po_agent_graph
from src.core.exceptions.business_exceptions import BatchNotFoundException
from src.core.services.audit_service import AuditService
from src.data.clients.postgres_client import AsyncSessionLocal
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.purchase_order_batch_repository import (
    PurchaseOrderBatchRepository,
)
from src.data.repositories.review_repository import ReviewRepository
from src.observability.logging.logger import logger


class PoBatchService:
    def __init__(
        self,
        batch_repository: PurchaseOrderBatchRepository,
        audit_service: AuditService,
    ):
        self.batch_repository = batch_repository
        self.audit_service = audit_service

    async def create_upload_batch(
        self,
        *,
        file_name: str,
        files_data: list[tuple[str, bytes]],
        uploaded_by: UUID,
    ) -> UUID:
        """Initializes the PO upload batch and file entries in UPLOADED status."""
        total_files = len(files_data)
        logger.info(
            "Initializing PO batch for file %s with %d files", file_name, total_files
        )

        batch = await self.batch_repository.create_batch(
            file_name=file_name,
            total_files=total_files,
            uploaded_by=uploaded_by,
        )

        for fname, _ in files_data:
            await self.batch_repository.create_batch_file(
                batch_id=batch.id,
                file_name=fname,
            )

        await self.audit_service.log_action(
            action="BATCH_CREATED",
            entity_type="PurchaseOrderUploadBatch",
            entity_id=batch.id,
            user_id=uploaded_by,
            metadata={"file_name": file_name, "total_files": total_files},
        )
        await self.batch_repository.commit()
        return batch.id

    async def process_batch_async(
        self,
        batch_id: UUID,
        files_data: list[tuple[str, bytes]],
        uploaded_by: UUID,
    ) -> None:
        """Asynchronously processes each PO file in the batch with isolation."""
        logger.info("Starting background PO processing for batch %s", batch_id)

        async with AsyncSessionLocal() as session:
            batch_repo = PurchaseOrderBatchRepository(session)
            batch = await batch_repo.get_by_id(batch_id)
            if not batch:
                logger.error("PO batch %s not found for background processing", batch_id)
                return
            batch.status = "PROCESSING"
            await batch_repo.update_batch(batch)
            await session.commit()

        async with AsyncSessionLocal() as session:
            batch_repo = PurchaseOrderBatchRepository(session)
            db_files = await batch_repo.get_batch_files(batch_id)
            file_name_to_id = {f.file_name: f.id for f in db_files}

        for fname, pdf_bytes in files_data:
            file_id = file_name_to_id.get(fname)
            if not file_id:
                logger.error("PO file record not found in batch for name: %s", fname)
                continue

            logger.info(
                "Processing PO file %s (ID: %s) of batch %s", fname, file_id, batch_id
            )

            async with AsyncSessionLocal() as session:
                try:
                    config = {
                        "configurable": {
                            "db": session,
                            "user_id": uploaded_by,
                            "pdf_bytes": pdf_bytes,
                            "file_id": file_id,
                        }
                    }
                    initial_state = PoUploadState(
                        batch_id=batch_id,
                        file_name=fname,
                        raw_text="",
                        batch_status="PROCESSING",
                    )

                    await po_agent_graph.ainvoke(initial_state, config=config)
                    await session.commit()
                    logger.info(
                        "Successfully imported PO file %s in batch %s", fname, batch_id
                    )

                except Exception as e:
                    await session.rollback()
                    logger.exception(
                        "Error processing PO file %s in batch %s: %s",
                        fname,
                        batch_id,
                        str(e),
                    )

                    async with AsyncSessionLocal() as fail_session:
                        fail_batch_repo = PurchaseOrderBatchRepository(fail_session)
                        fail_review_repo = ReviewRepository(fail_session)

                        b = await fail_batch_repo.get_by_id(batch_id)
                        if b:
                            b.processed_files += 1
                            b.failed_count += 1
                            await fail_batch_repo.update_batch(b)

                        error_payload = {
                            "reason": str(e),
                            "raw_text": "",
                        }
                        await fail_batch_repo.update_batch_file_status(
                            file_id=file_id,
                            status="FAILED",
                            error_message=json.dumps(error_payload),
                        )

                        review_item = await fail_review_repo.create_review_item(
                            batch_id=batch_id,
                            invoice_id=None,
                            review_reason="EXTRACTION_FAILED",
                        )

                        fail_audit_service = AuditService(AuditRepository(fail_session))
                        await fail_audit_service.log_action(
                            action="REVIEW_CREATED",
                            entity_type="ReviewQueue",
                            entity_id=review_item.id,
                            user_id=uploaded_by,
                            metadata={
                                "review_reason": "EXTRACTION_FAILED",
                                "error": str(e),
                            },
                        )
                        await fail_session.commit()

        async with AsyncSessionLocal() as session:
            batch_repo = PurchaseOrderBatchRepository(session)
            audit_service = AuditService(AuditRepository(session))

            batch = await batch_repo.get_by_id(batch_id)
            if batch:
                if batch.success_count == batch.total_files:
                    batch.status = "COMPLETED"
                elif batch.failed_count == batch.total_files:
                    batch.status = "FAILED"
                else:
                    batch.status = "PARTIAL_SUCCESS"

                batch.completed_at = datetime.now(UTC)
                await batch_repo.update_batch(batch)

                await audit_service.log_action(
                    action="BATCH_COMPLETED",
                    entity_type="PurchaseOrderUploadBatch",
                    entity_id=batch_id,
                    user_id=uploaded_by,
                    metadata={
                        "status": batch.status,
                        "success_count": batch.success_count,
                        "failed_count": batch.failed_count,
                        "pending_review_count": batch.pending_review_count,
                    },
                )
                await session.commit()
                logger.info(
                    "PO batch %s completed with status %s", batch_id, batch.status
                )

    @staticmethod
    def extract_zip_files(zip_bytes: bytes) -> list[tuple[str, bytes]]:
        """Extracts PDF files from a ZIP archive."""
        files = []
        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
                for zinfo in z.infolist():
                    if zinfo.is_dir() or not zinfo.filename.lower().endswith(".pdf"):
                        continue
                    filename = zinfo.filename.split("/")[-1]
                    if filename:
                        files.append((filename, z.read(zinfo)))
            return files
        except Exception as e:
            logger.error("Failed to unpack ZIP archive: %s", str(e))
            raise ValueError(f"Invalid ZIP archive: {str(e)}") from e

    async def get_batch_by_id(self, batch_id: UUID):
        batch = await self.batch_repository.get_by_id(batch_id)
        if not batch:
            raise BatchNotFoundException(f"Batch with ID {batch_id} not found.")
        return batch

    async def get_batch_purchase_orders(self, batch_id: UUID):
        await self.get_batch_by_id(batch_id)
        return await self.batch_repository.get_batch_purchase_orders(batch_id)
