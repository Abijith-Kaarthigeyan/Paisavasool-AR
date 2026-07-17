import asyncio
from uuid import UUID

from src.core.exceptions.business_exceptions import ValidationException
from src.core.services.batch_service import BatchService
from src.core.services.document_classification_agent import DocumentClassificationAgent
from src.core.services.grn_batch_service import GrnBatchService
from src.core.services.payment_upload_service import PaymentUploadService
from src.core.services.po_batch_service import PoBatchService
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.data.models.postgres.document_upload_session import (
    DocumentUploadFile,
    DocumentUploadSession,
)
from src.data.repositories.document_upload_repository import DocumentUploadRepository
from src.observability.logging.logger import logger
from src.schemas.document_upload import (
    CONFIDENCE_THRESHOLD,
    DocumentUploadFileConfirmation,
    DocumentUploadFileResponse,
    DocumentUploadIngestResponse,
    DocumentUploadSessionResponse,
)


class DocumentUploadService:
    """Orchestrates unified document upload: classify, confirm, and route to existing pipelines."""

    def __init__(
        self,
        document_upload_repository: DocumentUploadRepository,
        batch_service: BatchService,
        po_batch_service: PoBatchService,
        payment_upload_service: PaymentUploadService,
        grn_batch_service: GrnBatchService,
        classification_agent: DocumentClassificationAgent | None = None,
    ):
        self.document_upload_repository = document_upload_repository
        self.batch_service = batch_service
        self.po_batch_service = po_batch_service
        self.payment_upload_service = payment_upload_service
        self.grn_batch_service = grn_batch_service
        self.classification_agent = (
            classification_agent or DocumentClassificationAgent()
        )

    async def ingest(
        self,
        *,
        file_name: str,
        file_bytes: bytes,
        uploaded_by: UUID,
    ) -> DocumentUploadIngestResponse:
        """Expands ZIP/PDF, extracts text, classifies each file, and returns session summary."""
        lower_name = file_name.lower()
        if lower_name.endswith(".zip"):
            try:
                pdf_files = BatchService.extract_zip_files(file_bytes)
            except ValueError as e:
                raise ValidationException(str(e)) from e
            if not pdf_files:
                raise ValidationException("No PDF files found inside ZIP archive.")
        elif lower_name.endswith(".pdf"):
            pdf_files = [(file_name, file_bytes)]
        else:
            raise ValidationException("Only PDF and ZIP files are supported.")

        session = await self.document_upload_repository.create_session(
            source_file_name=file_name,
            uploaded_by=uploaded_by,
            status="CLASSIFYING",
        )

        requires_confirmation = False

        for pdf_name, pdf_bytes in pdf_files:
            upload_file = await self.document_upload_repository.create_file(
                session_id=session.id,
                file_name=pdf_name,
                file_data=pdf_bytes,
            )

            try:
                raw_text = PDFExtractionService.extract_text(pdf_bytes)
            except Exception as e:
                logger.warning(
                    "PDF extraction failed for %s in session %s: %s",
                    pdf_name,
                    session.id,
                    str(e),
                )
                raw_text = ""

            upload_file.raw_text = raw_text

            try:
                classification = await self.classification_agent.classify(
                    file_name=pdf_name,
                    raw_text=raw_text,
                )
            except Exception as e:
                logger.error(
                    "Classification failed for %s in session %s: %s",
                    pdf_name,
                    session.id,
                    str(e),
                )
                upload_file.predicted_type = "UNKNOWN"
                upload_file.confidence = 0.0
                upload_file.reasoning = [f"Classification failed: {str(e)}"]
                upload_file.status = "PENDING_CONFIRMATION"
                requires_confirmation = True
                await self.document_upload_repository.update_file(upload_file)
                continue

            upload_file.predicted_type = classification.document_type
            upload_file.confidence = float(classification.confidence)
            upload_file.reasoning = classification.reasoning

            if (
                classification.document_type != "UNKNOWN"
                and classification.confidence >= CONFIDENCE_THRESHOLD
            ):
                upload_file.confirmed_type = classification.document_type
                upload_file.status = "READY"
            else:
                upload_file.status = "PENDING_CONFIRMATION"
                requires_confirmation = True

            await self.document_upload_repository.update_file(upload_file)

        session.status = "AWAITING_CONFIRMATION"
        await self.document_upload_repository.update_session(session)

        refreshed = await self.document_upload_repository.get_session_by_id(session.id)
        assert refreshed is not None

        return DocumentUploadIngestResponse(
            session_id=refreshed.id,
            status=refreshed.status,
            files=self._map_files(refreshed.files),
            requires_confirmation=requires_confirmation,
        )

    async def confirm_routing(
        self,
        session_id: UUID,
        confirmations: list[DocumentUploadFileConfirmation],
    ) -> DocumentUploadSessionResponse:
        """Applies user overrides for ambiguous files and routes the session."""
        session = await self.document_upload_repository.get_session_by_id(session_id)
        if not session:
            raise ValidationException(
                f"Document upload session {session_id} not found."
            )

        if session.status not in ("AWAITING_CONFIRMATION", "CLASSIFYING"):
            raise ValidationException(
                f"Session {session_id} cannot be confirmed in status {session.status}."
            )

        confirmation_map = {c.file_id: c.document_type for c in confirmations}
        session_files = {f.id: f for f in session.files}

        for file_id, doc_type in confirmation_map.items():
            upload_file = session_files.get(file_id)
            if not upload_file:
                raise ValidationException(f"File {file_id} not found in session.")
            if upload_file.status not in ("PENDING_CONFIRMATION", "READY"):
                raise ValidationException(
                    f"File {file_id} cannot be confirmed in status {upload_file.status}."
                )
            upload_file.confirmed_type = doc_type
            if upload_file.status == "PENDING_CONFIRMATION":
                upload_file.status = "READY"
            await self.document_upload_repository.update_file(upload_file)

        pending = [
            f
            for f in session.files
            if f.status == "PENDING_CONFIRMATION" or not f.confirmed_type
        ]
        if pending:
            names = ", ".join(f.file_name for f in pending)
            raise ValidationException(
                f"All files must be confirmed before routing. Pending: {names}"
            )

        return await self.route_session(session_id)

    async def route_session(self, session_id: UUID) -> DocumentUploadSessionResponse:
        """Routes confirmed files to invoice, PO, GRN, or payment upload pipelines."""
        session = await self.document_upload_repository.get_session_by_id(session_id)
        if not session:
            raise ValidationException(
                f"Document upload session {session_id} not found."
            )

        routable = [
            f for f in session.files if f.status == "READY" and f.confirmed_type
        ]
        if not routable:
            raise ValidationException(f"No routable files in session {session_id}.")

        session.status = "ROUTING"
        await self.document_upload_repository.update_session(session)

        invoice_files = [f for f in routable if f.confirmed_type == "INVOICE"]
        po_files = [f for f in routable if f.confirmed_type == "PURCHASE_ORDER"]
        grn_files = [f for f in routable if f.confirmed_type == "GRN"]

        batch_id: UUID | None = None
        if invoice_files:
            files_data = [
                (f.file_name, f.file_data)
                for f in invoice_files
                if f.file_data is not None
            ]
            routed_names = {name for name, _ in files_data}
            if not files_data:
                session = await self._reload_session(session_id)
                for f in session.files:
                    if f.confirmed_type == "INVOICE":
                        f.status = "FAILED"
                        f.error_message = "Missing PDF data for routing."
                        await self.document_upload_repository.update_file(f)
            else:
                try:
                    uploaded_by = session.uploaded_by
                    source_file_name = session.source_file_name
                    batch_id = await self.batch_service.create_upload_batch(
                        file_name=source_file_name,
                        files_data=files_data,
                        uploaded_by=uploaded_by,
                    )
                    # create_upload_batch commits the shared session; reload ORM state.
                    session = await self._reload_session(session_id)
                    for f in session.files:
                        if f.file_name not in routed_names:
                            continue
                        f.status = "ROUTED"
                        f.target_type = "INVOICE_BATCH"
                        f.target_id = batch_id
                        f.file_data = None
                        await self.document_upload_repository.update_file(f)

                    asyncio.create_task(
                        self.batch_service.process_batch_async(
                            batch_id=batch_id,
                            files_data=files_data,
                            uploaded_by=uploaded_by,
                        )
                    )
                except Exception as e:
                    logger.exception(
                        "Failed to route invoice files for session %s: %s",
                        session_id,
                        str(e),
                    )
                    session = await self._reload_session(session_id)
                    for f in session.files:
                        if (
                            f.confirmed_type == "INVOICE"
                            and f.file_name in routed_names
                        ):
                            f.status = "FAILED"
                            f.error_message = str(e)
                            await self.document_upload_repository.update_file(f)

        session = await self._reload_session(session_id)
        if po_files:
            files_data = [
                (f.file_name, f.file_data) for f in po_files if f.file_data is not None
            ]
            routed_names = {name for name, _ in files_data}
            if not files_data:
                for f in session.files:
                    if f.confirmed_type == "PURCHASE_ORDER":
                        f.status = "FAILED"
                        f.error_message = "Missing PDF data for routing."
                        await self.document_upload_repository.update_file(f)
            else:
                try:
                    uploaded_by = session.uploaded_by
                    source_file_name = session.source_file_name
                    po_batch_id = await self.po_batch_service.create_upload_batch(
                        file_name=source_file_name,
                        files_data=files_data,
                        uploaded_by=uploaded_by,
                    )
                    session = await self._reload_session(session_id)
                    for f in session.files:
                        if f.file_name not in routed_names:
                            continue
                        f.status = "ROUTED"
                        f.target_type = "PO_BATCH"
                        f.target_id = po_batch_id
                        f.file_data = None
                        await self.document_upload_repository.update_file(f)

                    asyncio.create_task(
                        self.po_batch_service.process_batch_async(
                            batch_id=po_batch_id,
                            files_data=files_data,
                            uploaded_by=uploaded_by,
                        )
                    )
                except Exception as e:
                    logger.exception(
                        "Failed to route PO files for session %s: %s",
                        session_id,
                        str(e),
                    )
                    session = await self._reload_session(session_id)
                    for f in session.files:
                        if (
                            f.confirmed_type == "PURCHASE_ORDER"
                            and f.file_name in routed_names
                        ):
                            f.status = "FAILED"
                            f.error_message = str(e)
                            await self.document_upload_repository.update_file(f)

        session = await self._reload_session(session_id)
        if grn_files:
            files_data = [
                (f.file_name, f.file_data) for f in grn_files if f.file_data is not None
            ]
            routed_names = {name for name, _ in files_data}
            if not files_data:
                for f in session.files:
                    if f.confirmed_type == "GRN":
                        f.status = "FAILED"
                        f.error_message = "Missing PDF data for routing."
                        await self.document_upload_repository.update_file(f)
            else:
                try:
                    uploaded_by = session.uploaded_by
                    source_file_name = session.source_file_name
                    grn_batch_id = await self.grn_batch_service.create_upload_batch(
                        file_name=source_file_name,
                        files_data=files_data,
                        uploaded_by=uploaded_by,
                    )
                    session = await self._reload_session(session_id)
                    for f in session.files:
                        if f.file_name not in routed_names:
                            continue
                        f.status = "ROUTED"
                        f.target_type = "GRN_BATCH"
                        f.target_id = grn_batch_id
                        f.file_data = None
                        await self.document_upload_repository.update_file(f)

                    asyncio.create_task(
                        self.grn_batch_service.process_batch_async(
                            batch_id=grn_batch_id,
                            files_data=files_data,
                            uploaded_by=uploaded_by,
                        )
                    )
                except Exception as e:
                    logger.exception(
                        "Failed to route GRN files for session %s: %s",
                        session_id,
                        str(e),
                    )
                    session = await self._reload_session(session_id)
                    for f in session.files:
                        if f.confirmed_type == "GRN" and f.file_name in routed_names:
                            f.status = "FAILED"
                            f.error_message = str(e)
                            await self.document_upload_repository.update_file(f)

        session = await self._reload_session(session_id)
        for f in session.files:
            if f.confirmed_type != "PAYMENT" or f.status != "READY":
                continue
            try:
                has_text = bool(f.raw_text and f.raw_text.strip())
                payment_upload = (
                    await self.payment_upload_service.process_payment_upload(
                        file_name=f.file_name,
                        raw_text=f.raw_text if has_text else None,
                        pdf_bytes=f.file_data if f.file_data else None,
                        uploaded_by=session.uploaded_by,
                    )
                )
                f.status = "ROUTED"
                f.target_type = "PAYMENT_UPLOAD"
                f.target_id = payment_upload.id
                f.file_data = None
                await self.document_upload_repository.update_file(f)
            except Exception as e:
                logger.exception(
                    "Failed to route payment file %s in session %s: %s",
                    f.file_name,
                    session_id,
                    str(e),
                )
                f.status = "FAILED"
                f.error_message = str(e)
                await self.document_upload_repository.update_file(f)

        finalized = await self._finalize_session(session_id)
        return self._map_session(finalized)

    async def get_session_status(
        self, session_id: UUID
    ) -> DocumentUploadSessionResponse:
        """Returns aggregated per-file status and routing targets for a session."""
        session = await self._reload_session(session_id)
        return self._map_session(session)

    async def _reload_session(self, session_id: UUID) -> DocumentUploadSession:
        session = await self.document_upload_repository.get_session_by_id(session_id)
        if not session:
            raise ValidationException(
                f"Document upload session {session_id} not found."
            )
        return session

    async def _finalize_session(self, session_id: UUID) -> DocumentUploadSession:
        session = await self._reload_session(session_id)

        files = session.files
        if any(f.status == "FAILED" for f in files) and all(
            f.status in ("ROUTED", "FAILED") for f in files
        ):
            session.status = (
                "FAILED" if all(f.status == "FAILED" for f in files) else "COMPLETED"
            )
        elif all(f.status == "ROUTED" for f in files) or any(
            f.status == "FAILED" for f in files
        ):
            session.status = "COMPLETED"
        else:
            session.status = "ROUTING"

        await self.document_upload_repository.update_session(session)
        return await self._reload_session(session_id)

    @staticmethod
    def _map_files(files: list[DocumentUploadFile]) -> list[DocumentUploadFileResponse]:
        return [
            DocumentUploadFileResponse(
                id=file.id,
                file_name=file.file_name,
                predicted_type=file.predicted_type,
                confirmed_type=file.confirmed_type,
                confidence=float(file.confidence)
                if file.confidence is not None
                else None,
                reasoning=file.reasoning,
                status=file.status,
                target_type=file.target_type,
                target_id=file.target_id,
                error_message=file.error_message,
                created_at=file.created_at,
                updated_at=file.updated_at,
            )
            for file in files
        ]

    def _map_session(
        self, session: DocumentUploadSession
    ) -> DocumentUploadSessionResponse:
        return DocumentUploadSessionResponse(
            id=session.id,
            source_file_name=session.source_file_name,
            uploaded_by=session.uploaded_by,
            status=session.status,
            files=self._map_files(list(session.files)),
            created_at=session.created_at,
            updated_at=session.updated_at,
        )
