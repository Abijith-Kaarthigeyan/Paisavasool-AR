import io
import json
import zipfile
from datetime import UTC, datetime
from uuid import UUID

from src.control.agents.po_extraction_agent import PoUploadState, po_agent_graph
from src.core.exceptions.business_exceptions import BatchNotFoundException
from src.core.services.audit_service import AuditService
from src.core.storage.po_document_storage import (
    get_po_document_storage,
    safe_po_filename,
)
from src.data.clients.postgres_client import AsyncSessionLocal
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.purchase_order_batch_repository import (
    PurchaseOrderBatchRepository,
)
from src.observability.logging.logger import logger


# Batches stuck in PROCESSING with unfinished files (e.g. after a crashed
# review_queue FK failure) are finalized when status is polled.
_STUCK_BATCH_GRACE_SECONDS = 120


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

            source_file_path: str | None = None
            try:
                relative_path = (
                    f"{batch_id}/{file_id}_{safe_po_filename(fname)}"
                )
                storage = get_po_document_storage()
                storage.write_bytes(relative_path, pdf_bytes)
                source_file_path = relative_path

                async with AsyncSessionLocal() as path_session:
                    path_repo = PurchaseOrderBatchRepository(path_session)
                    await path_repo.update_batch_file_source_path(
                        file_id=file_id,
                        source_file_path=source_file_path,
                    )
                    await path_session.commit()
                logger.info(
                    "Stored source PDF for PO file %s at %s", fname, source_file_path
                )
            except Exception:
                logger.exception(
                    "Failed to persist source PDF for PO file %s in batch %s",
                    fname,
                    batch_id,
                )

            async with AsyncSessionLocal() as session:
                try:
                    config = {
                        "configurable": {
                            "db": session,
                            "user_id": uploaded_by,
                            "pdf_bytes": pdf_bytes,
                            "file_id": file_id,
                            "source_file_path": source_file_path,
                            "source_file_name": fname,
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

                    # Never write PO batch IDs into invoice review_queue (FK mismatch).
                    async with AsyncSessionLocal() as fail_session:
                        fail_batch_repo = PurchaseOrderBatchRepository(fail_session)

                        b = await fail_batch_repo.get_by_id(batch_id)
                        if b:
                            b.processed_files += 1
                            b.failed_count += 1
                            await fail_batch_repo.update_batch(b)

                        error_payload = {
                            "reason": "EXTRACTION_FAILED",
                            "raw_text": "",
                            "detail": str(e),
                        }
                        await fail_batch_repo.update_batch_file_status(
                            file_id=file_id,
                            status="FAILED",
                            error_message=json.dumps(error_payload),
                        )

                        fail_audit_service = AuditService(AuditRepository(fail_session))
                        await fail_audit_service.log_action(
                            action="PO_FILE_FAILED",
                            entity_type="PurchaseOrderUploadFile",
                            entity_id=file_id,
                            user_id=uploaded_by,
                            metadata={
                                "batch_id": str(batch_id),
                                "file_name": fname,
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
        await self._reconcile_stuck_batch(batch)
        # Reload so response includes reconciled file/batch fields.
        refreshed = await self.batch_repository.get_by_id(batch_id)
        return refreshed or batch

    async def _reconcile_stuck_batch(self, batch) -> None:
        """Finalize batches left in PROCESSING after a crashed worker."""
        if batch.status != "PROCESSING":
            return

        uploaded_at = batch.uploaded_at
        if uploaded_at is None:
            return
        if uploaded_at.tzinfo is None:
            uploaded_at = uploaded_at.replace(tzinfo=UTC)
        age_seconds = (datetime.now(UTC) - uploaded_at).total_seconds()
        if age_seconds < _STUCK_BATCH_GRACE_SECONDS:
            return

        unfinished = [
            f
            for f in (batch.files or [])
            if f.status in ("UPLOADED", "EXTRACTED", "PENDING_REVIEW")
        ]
        if not unfinished and batch.processed_files >= batch.total_files:
            if batch.success_count == batch.total_files:
                batch.status = "COMPLETED"
            elif batch.failed_count == batch.total_files:
                batch.status = "FAILED"
            else:
                batch.status = "PARTIAL_SUCCESS"
            batch.completed_at = datetime.now(UTC)
            await self.batch_repository.update_batch(batch)
            await self.batch_repository.commit()
            logger.warning(
                "Reconciled stuck PO batch %s to status %s", batch.id, batch.status
            )
            return

        if not unfinished:
            return

        from src.data.repositories.purchase_order_repository import (
            PurchaseOrderRepository,
        )

        po_repo = PurchaseOrderRepository(self.batch_repository.db)

        for file in unfinished:
            original_status = file.status
            reason = (
                "DUPLICATE_PO"
                if original_status == "PENDING_REVIEW"
                else "EXTRACTION_FAILED"
            )
            existing_payload: dict = {}
            if file.error_message:
                try:
                    parsed = json.loads(file.error_message)
                    if isinstance(parsed, dict):
                        existing_payload = parsed
                        reason = parsed.get("reason") or reason
                except (json.JSONDecodeError, TypeError):
                    pass

            if reason != "DUPLICATE_PO" or not existing_payload.get("existing_po_id"):
                existing_po_id = await self._infer_duplicate_po_id(
                    po_repo, file.file_name
                )
                if existing_po_id:
                    reason = "DUPLICATE_PO"
                    existing_payload["existing_po_id"] = str(existing_po_id)

            error_payload = {
                **existing_payload,
                "reason": reason,
                "raw_text": existing_payload.get("raw_text", ""),
            }
            file.source_file_path = None
            await self.batch_repository.update_batch_file_status(
                file_id=file.id,
                status="FAILED",
                error_message=json.dumps(error_payload),
            )
            batch.failed_count += 1
            batch.processed_files += 1
            if original_status == "PENDING_REVIEW" and batch.pending_review_count > 0:
                batch.pending_review_count = max(0, batch.pending_review_count - 1)

        if batch.success_count == batch.total_files:
            batch.status = "COMPLETED"
        elif batch.failed_count >= batch.total_files:
            batch.status = "FAILED"
        else:
            batch.status = "PARTIAL_SUCCESS"
        batch.completed_at = datetime.now(UTC)
        batch.processed_files = min(batch.processed_files, batch.total_files)
        await self.batch_repository.update_batch(batch)
        await self.batch_repository.commit()
        logger.warning(
            "Reconciled stuck PO batch %s (%d unfinished file(s)) to status %s",
            batch.id,
            len(unfinished),
            batch.status,
        )

    @staticmethod
    async def _infer_duplicate_po_id(po_repo, file_name: str) -> UUID | None:
        """Best-effort match of an existing PO from a stuck upload filename."""
        import re

        from src.core.services.normalization_service import NormalizationService

        candidates = re.findall(
            r"(PO[-_]?[A-Z0-9]+(?:[-_][A-Z0-9]+)*)",
            file_name or "",
            flags=re.IGNORECASE,
        )
        for raw in candidates:
            normalized = NormalizationService.normalize_po_number(raw)
            if not normalized:
                continue
            matches = await po_repo.find_by_po_number(normalized)
            if len(matches) == 1:
                return matches[0].id
        return None

    async def get_batch_purchase_orders(self, batch_id: UUID):
        await self.get_batch_by_id(batch_id)
        return await self.batch_repository.get_batch_purchase_orders(batch_id)
