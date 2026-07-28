import base64
import json
import os
import uuid

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from src.config.settings import Settings
from src.core.services.audit_service import AuditService
from src.core.services.email_qualification_service import EmailQualificationService
from src.core.services.payment_matching_trigger_service import (
    PaymentMatchingTriggerService,
)
from src.core.services.payment_upload_service import (
    SYSTEM_USER_ID,
    PaymentUploadService,
)
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.data.clients.postgres_client import AsyncSessionLocal
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.observability.logging.logger import logger

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
]


class EmailReaderService:
    """Service for checking the Gmail inbox for unread payment emails,

    qualifying them, extracting content, and initiating payment ingestion.
    """

    def __init__(
        self, payment_upload_service: PaymentUploadService, settings: Settings
    ):
        """Initializes the email reader service.

        Args:
            payment_upload_service: Service to handle upload creation and trigger matching.
            settings: Configuration settings.
        """
        self.payment_upload_service = payment_upload_service
        self.settings = settings

    def _get_gmail_service(self):
        """Builds and returns the Gmail API client.

        Handles token loading, validation, and auto-refresh using the Desktop OAuth setup.
        """
        creds = None
        token_path = self.settings.GMAIL_TOKEN_PATH

        # 1. Attempt to load from path
        if token_path and os.path.exists(token_path):
            try:
                creds = Credentials.from_authorized_user_file(token_path, SCOPES)
            except Exception as e:
                logger.error(
                    "Failed to load token file from path %s: %s", token_path, e
                )

        # 2. Fallback to loaded token JSON from settings/env
        if (not creds or not creds.valid) and self.settings.GMAIL_TOKEN_JSON:
            try:
                token_data = json.loads(self.settings.GMAIL_TOKEN_JSON)
                creds = Credentials.from_authorized_user_info(token_data, SCOPES)
            except Exception as e:
                logger.error(
                    "Failed to load token from GMAIL_TOKEN_JSON configuration: %s", e
                )

        # 3. Refresh if expired
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                logger.error("Failed to refresh Gmail API credentials: %s", e)
            else:
                # Persist separately so a write failure does not discard a successful refresh.
                if token_path:
                    try:
                        with open(token_path, "w") as token_file:
                            token_file.write(creds.to_json())
                    except Exception as e:
                        logger.warning(
                            "Refreshed Gmail credentials but failed to persist token to %s: %s",
                            token_path,
                            e,
                        )

        if not creds or not creds.valid:
            logger.error(
                "Gmail authentication credentials are missing, expired, or invalid."
            )
            raise ValueError(
                "Gmail credentials not available. Automated email ingestion aborted."
            )

        return build("gmail", "v1", credentials=creds)

    async def process_unread_emails(self) -> None:
        """Connects to Gmail, scans for unread emails, and processes them one by one.

        Each email is processed within its own database transaction scope to isolate failures.
        """
        logger.info("Starting unread email scan...")
        try:
            service = self._get_gmail_service()
        except Exception as e:
            logger.error("Failed to connect to Gmail: %s", e)
            return

        try:
            # Fetch unread emails
            results = (
                service.users().messages().list(userId="me", q="is:unread").execute()
            )
            messages = results.get("messages", [])
        except Exception as e:
            logger.error("Failed to retrieve unread messages: %s", e)
            return

        if not messages:
            logger.info("No unread messages found in inbox.")
            return

        logger.info("Found %d unread emails to process.", len(messages))

        for msg_info in messages:
            message_id = msg_info["id"]
            file_name = f"EMAIL_{message_id}"

            # Generate a deterministic UUIDv5 for the email metadata (reusable for non-DB logs)
            email_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, f"gmail:{message_id}")

            # 1. Immediate Audit Log: PAYMENT_EMAIL_RECEIVED
            async with AsyncSessionLocal() as db:
                audit_repo = AuditRepository(db)
                audit_service = AuditService(audit_repo)
                await audit_service.log_event(
                    action="PAYMENT_EMAIL_RECEIVED",
                    entity_type="PaymentEmail",
                    entity_id=email_uuid,
                    user_id=SYSTEM_USER_ID,
                    metadata={"message_id": message_id},
                )
                await audit_repo.commit()

            # 2. Duplicate Protection Check
            async with AsyncSessionLocal() as db:
                repo = PaymentUploadRepository(db)
                existing = await repo.get_by_file_name(file_name)
                if existing:
                    logger.info(
                        "Email %s already ingested as %s. Logging duplicate and skipping.",
                        message_id,
                        existing.id,
                    )
                    audit_repo = AuditRepository(db)
                    audit_service = AuditService(audit_repo)
                    await audit_service.log_event(
                        action="PAYMENT_EMAIL_DUPLICATE",
                        entity_type="PaymentEmail",
                        entity_id=email_uuid,
                        user_id=SYSTEM_USER_ID,
                        metadata={"message_id": message_id},
                    )
                    await audit_repo.commit()
                    self._mark_as_read(service, message_id)
                    continue

            # 3. Retrieve full message details
            try:
                msg = (
                    service.users()
                    .messages()
                    .get(userId="me", id=message_id, format="full")
                    .execute()
                )
                headers = msg.get("payload", {}).get("headers", [])
                subject = next(
                    (h["value"] for h in headers if h["name"].lower() == "subject"), ""
                )
            except Exception as e:
                logger.error("Gmail API error fetching email %s: %s", message_id, e)
                async with AsyncSessionLocal() as db:
                    audit_repo = AuditRepository(db)
                    audit_service = AuditService(audit_repo)
                    await audit_service.log_event(
                        action="PAYMENT_EMAIL_FAILED",
                        entity_type="PaymentEmail",
                        entity_id=email_uuid,
                        user_id=SYSTEM_USER_ID,
                        metadata={
                            "failure_reason": "GMAIL_API_ERROR",
                            "message_id": message_id,
                            "error": str(e),
                        },
                    )
                    await audit_repo.commit()
                continue

            # 4. Extract text content (handles PDF attachments or email body)
            try:
                raw_text, is_pdf = self._extract_email_content(service, msg)
            except Exception as e:
                error_str = str(e)
                reason = "ATTACHMENT_DOWNLOAD_FAILED"
                if "PDF_EXTRACTION_FAILED" in error_str:
                    reason = "PDF_EXTRACTION_FAILED"
                elif "ATTACHMENT_DOWNLOAD_FAILED" in error_str:
                    reason = "ATTACHMENT_DOWNLOAD_FAILED"
                else:
                    reason = (
                        "PDF_EXTRACTION_FAILED"
                        if "pdf" in error_str.lower()
                        else "ATTACHMENT_DOWNLOAD_FAILED"
                    )

                logger.error(
                    "Email content extraction failed for %s: %s", message_id, e
                )
                async with AsyncSessionLocal() as db:
                    audit_repo = AuditRepository(db)
                    audit_service = AuditService(audit_repo)
                    await audit_service.log_event(
                        action="PAYMENT_EMAIL_FAILED",
                        entity_type="PaymentEmail",
                        entity_id=email_uuid,
                        user_id=SYSTEM_USER_ID,
                        metadata={
                            "failure_reason": reason,
                            "message_id": message_id,
                            "error": error_str,
                        },
                    )
                    await audit_repo.commit()
                continue

            # 5. Deterministic Email Qualification Check
            is_qualified, rejection_reason = EmailQualificationService.qualify_email(
                subject=subject,
                body=raw_text,
                has_pdf=is_pdf,
            )

            if not is_qualified:
                logger.info(
                    "Email %s rejected. Reason: %s.", message_id, rejection_reason
                )
                async with AsyncSessionLocal() as db:
                    audit_repo = AuditRepository(db)
                    audit_service = AuditService(audit_repo)
                    await audit_service.log_event(
                        action="PAYMENT_EMAIL_REJECTED",
                        entity_type="PaymentEmail",
                        entity_id=email_uuid,
                        user_id=SYSTEM_USER_ID,
                        metadata={
                            "reason": rejection_reason,
                            "message_id": message_id,
                        },
                    )
                    await audit_repo.commit()
                self._mark_as_read(service, message_id)
                continue

            # 6. Process qualified email
            async with AsyncSessionLocal() as db:
                repo = PaymentUploadRepository(db)
                try:
                    audit_repo = AuditRepository(db)
                    audit_service = AuditService(audit_repo)
                    trigger_service = PaymentMatchingTriggerService(
                        payment_upload_repository=repo,
                        audit_service=audit_service,
                    )
                    upload_service = PaymentUploadService(
                        payment_upload_repository=repo,
                        matching_trigger_service=trigger_service,
                        audit_service=audit_service,
                    )

                    await upload_service.create_upload(
                        raw_text=raw_text,
                        file_name=file_name,
                        uploaded_by=SYSTEM_USER_ID,
                    )

                    await repo.commit()

                    # Mark email as read in Gmail only after successful DB commit
                    self._mark_as_read(service, message_id)
                    logger.info(
                        "Successfully processed qualified email %s.", message_id
                    )

                except Exception as e:
                    await repo.rollback()
                    error_str = str(e)

                    reason = "UPLOAD_CREATION_FAILED"
                    if (
                        "matching" in error_str.lower()
                        or "trigger" in error_str.lower()
                        or "workflow" in error_str.lower()
                    ):
                        reason = "MATCHING_TRIGGER_FAILED"

                    logger.error("Failed to ingest payment email %s: %s", message_id, e)

                    # Log failure in a separate database session
                    async with AsyncSessionLocal() as fail_db:
                        fail_audit_repo = AuditRepository(fail_db)
                        fail_audit_service = AuditService(fail_audit_repo)
                        await fail_audit_service.log_event(
                            action="PAYMENT_EMAIL_FAILED",
                            entity_type="PaymentEmail",
                            entity_id=email_uuid,
                            user_id=SYSTEM_USER_ID,
                            metadata={
                                "failure_reason": reason,
                                "message_id": message_id,
                                "error": error_str,
                            },
                        )
                        await fail_audit_repo.commit()

    def _extract_email_content(self, service, msg: dict) -> tuple[str, bool]:
        """Extracts plain text content from the email body or its PDF attachments.

        Args:
            service: Gmail service client.
            msg: Gmail message resource dict.

        Returns:
            A tuple (raw_text, is_pdf_attachment).
        """
        payload = msg.get("payload", {})
        plain_texts = []
        html_texts = []
        pdf_attachments = []

        def parse_parts(parts):
            for part in parts:
                mime_type = part.get("mimeType")
                filename = part.get("filename")
                body = part.get("body", {})
                data = body.get("data")
                attachment_id = body.get("attachmentId")

                if mime_type == "text/plain" and data and not filename:
                    try:
                        decoded = base64.urlsafe_b64decode(data.encode("UTF-8")).decode(
                            "UTF-8", errors="ignore"
                        )
                        plain_texts.append(decoded)
                    except Exception as e:
                        logger.error("Error decoding plain text part: %s", e)
                elif mime_type == "text/html" and data and not filename:
                    try:
                        decoded = base64.urlsafe_b64decode(data.encode("UTF-8")).decode(
                            "UTF-8", errors="ignore"
                        )
                        html_texts.append(decoded)
                    except Exception as e:
                        logger.error("Error decoding HTML part: %s", e)
                elif mime_type == "application/pdf" and filename and attachment_id:
                    pdf_attachments.append((filename, attachment_id))
                elif "parts" in part:
                    parse_parts(part["parts"])

        # Walk parts
        if "parts" in payload:
            parse_parts(payload["parts"])
        else:
            mime_type = payload.get("mimeType")
            body = payload.get("body", {})
            data = body.get("data")
            if data and mime_type == "text/plain":
                try:
                    decoded = base64.urlsafe_b64decode(data.encode("UTF-8")).decode(
                        "UTF-8", errors="ignore"
                    )
                    plain_texts.append(decoded)
                except Exception as e:
                    logger.error("Error decoding plain text body: %s", e)
            elif data and mime_type == "text/html":
                try:
                    decoded = base64.urlsafe_b64decode(data.encode("UTF-8")).decode(
                        "UTF-8", errors="ignore"
                    )
                    html_texts.append(decoded)
                except Exception as e:
                    logger.error("Error decoding HTML body: %s", e)

        # Case 1: Email contains PDF attachment(s)
        if pdf_attachments:
            logger.info("Found %d PDF attachment(s) in email.", len(pdf_attachments))
            extracted_pdf_texts = []
            for filename, attachment_id in pdf_attachments:
                try:
                    try:
                        attachment = (
                            service.users()
                            .messages()
                            .attachments()
                            .get(userId="me", messageId=msg["id"], id=attachment_id)
                            .execute()
                        )
                        att_data = attachment.get("data")
                    except Exception as e:
                        raise ValueError(f"ATTACHMENT_DOWNLOAD_FAILED: {str(e)}") from e

                    if att_data:
                        pdf_bytes = base64.urlsafe_b64decode(att_data.encode("UTF-8"))
                        try:
                            pdf_text = PDFExtractionService.extract_text(pdf_bytes)
                        except Exception as e:
                            raise ValueError(f"PDF_EXTRACTION_FAILED: {str(e)}") from e

                        if pdf_text:
                            extracted_pdf_texts.append(pdf_text)
                except Exception as e:
                    logger.error(
                        "Failed to retrieve or extract PDF attachment %s: %s",
                        filename,
                        e,
                    )
                    raise e

            if extracted_pdf_texts:
                return "\n\n".join(extracted_pdf_texts).strip(), True

        # Case 2: Email contains no attachments (or PDF extractions failed) -> fallback to body
        if plain_texts:
            return "\n\n".join(plain_texts).strip(), False
        if html_texts:
            return html_texts[0].strip(), False

        return "", False

    def _mark_as_read(self, service, message_id: str) -> None:
        """Removes the UNREAD label from a message in Gmail."""
        try:
            service.users().messages().batchModify(
                userId="me",
                body={"ids": [message_id], "removeLabelIds": ["UNREAD"]},
            ).execute()
            logger.info("Marked message %s as read.", message_id)
        except Exception as e:
            logger.error(
                "Failed to mark message %s as read in Gmail: %s", message_id, e
            )
