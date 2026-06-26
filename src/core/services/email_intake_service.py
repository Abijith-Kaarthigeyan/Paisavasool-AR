import base64
import json
import os
import uuid
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from src.config.settings import settings
from src.core.services.audit_service import AuditService
from src.core.services.email_classification_agent import EmailIntakeClassificationAgent
from src.core.services.email_header_utils import extract_thread_metadata
from src.core.services.pdf_extraction_service import PDFExtractionService
from src.core.services.raw_content_builder import RawContentBuilder
from src.core.services.routing_service import SYSTEM_USER_ID, RoutingService
from src.data.clients.postgres_client import AsyncSessionLocal
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.email_intake_repository import EmailIntakeRepository
from src.observability.logging.logger import logger
from src.observability.metrics import metrics_manager

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
]


class EmailIntakeService:
    """Service responsible for coordinates email retrieval, content extraction, classification, and routing."""

    def __init__(
        self,
        classification_agent: EmailIntakeClassificationAgent,
        routing_service: RoutingService,
    ) -> None:
        """Initializes the email intake service.

        Args:
            classification_agent: Agent to classify email category.
            routing_service: Service to route classified emails.
        """
        self.classification_agent = classification_agent
        self.routing_service = routing_service

    def _get_gmail_service(self) -> Any:
        """Builds and returns the Gmail API client.

        Handles credentials loading, validation, and refresh using the Desktop OAuth setup.
        """
        creds = None
        token_path = settings.GMAIL_TOKEN_PATH

        if token_path and os.path.exists(token_path):
            try:
                creds = Credentials.from_authorized_user_file(token_path, SCOPES)
            except Exception as e:
                logger.error(
                    "Failed to load Gmail credentials token from path %s: %s",
                    token_path,
                    e,
                )

        if (not creds or not creds.valid) and settings.GMAIL_TOKEN_JSON:
            try:
                token_data = json.loads(settings.GMAIL_TOKEN_JSON)
                creds = Credentials.from_authorized_user_info(token_data, SCOPES)
            except Exception as e:
                logger.error("Failed to load credentials from GMAIL_TOKEN_JSON: %s", e)

        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                if token_path:
                    with open(token_path, "w") as token_file:
                        token_file.write(creds.to_json())
            except Exception as e:
                logger.error("Failed to refresh Gmail API credentials: %s", e)

        if not creds or not creds.valid:
            logger.error("Gmail credentials are missing, expired, or invalid.")
            raise ValueError("Gmail credentials not available.")

        return build("gmail", "v1", credentials=creds)

    async def process_unread_emails(self) -> None:
        """Connects to Gmail, scans for unread emails, classifies, and routes them.

        Processes each email within its own database transaction scope to isolate failures.
        """
        logger.info("Starting email intake scan...")
        try:
            service = self._get_gmail_service()
            results = (
                service.users().messages().list(userId="me", q="is:unread").execute()
            )
            messages = results.get("messages", [])
        except Exception as e:
            logger.error("Failed to retrieve unread messages from Gmail: %s", e)
            return

        if not messages:
            logger.info("No unread emails found in inbox.")
            return

        logger.info("Found %d unread emails to process.", len(messages))

        for msg_info in messages:
            message_id = msg_info["id"]
            email_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, f"gmail:{message_id}")

            # 1. Check database level duplicate protection (Idempotency)
            async with AsyncSessionLocal() as db:
                intake_repo = EmailIntakeRepository(db)
                audit_service = AuditService(AuditRepository(db))

                existing = await intake_repo.get_by_message_id(message_id)
                if existing:
                    logger.info(
                        "Email message_id=%s has already been processed (status=%s). Skipping.",
                        message_id,
                        existing.routing_status,
                    )
                    await audit_service.log_event(
                        action="EMAIL_DUPLICATE",
                        entity_type="EmailIntake",
                        entity_id=existing.id,
                        user_id=SYSTEM_USER_ID,
                        metadata={"message_id": message_id},
                    )
                    await db.commit()
                    self._mark_as_read(service, message_id)
                    continue

            # 2. Fetch full message details
            try:
                msg = (
                    service.users()
                    .messages()
                    .get(userId="me", id=message_id, format="full")
                    .execute()
                )
                headers = msg.get("payload", {}).get("headers", [])
                thread_meta = extract_thread_metadata(msg)
                subject = next(
                    (h["value"] for h in headers if h["name"].lower() == "subject"), ""
                )
                sender = next(
                    (h["value"] for h in headers if h["name"].lower() == "from"), ""
                )

                # Extract clean customer email address from "Sender Name <email@company.com>" format
                customer_email = sender
                if "<" in sender and ">" in sender:
                    customer_email = sender.split("<")[1].split(">")[0].strip()
            except Exception as e:
                logger.error(
                    "Gmail API error fetching email details for %s: %s", message_id, e
                )
                continue

            # Log received event
            async with AsyncSessionLocal() as db:
                audit_service = AuditService(AuditRepository(db))
                await audit_service.log_event(
                    action="EMAIL_RECEIVED",
                    entity_type="EmailIntake",
                    entity_id=email_uuid,
                    user_id=SYSTEM_USER_ID,
                    metadata={
                        "message_id": message_id,
                        "subject": subject,
                        "sender": sender,
                    },
                )
                await db.commit()

            # 3. Extract text content (body and PDF attachments)
            try:
                body_text, attachment_text = self._extract_email_elements(service, msg)
                raw_content = RawContentBuilder.build(
                    subject=subject,
                    body=body_text,
                    attachment_text=attachment_text,
                )
            except Exception as e:
                logger.error(
                    "Failed to extract content for email %s: %s", message_id, e
                )
                async with AsyncSessionLocal() as db:
                    audit_service = AuditService(AuditRepository(db))
                    await audit_service.log_event(
                        action="EMAIL_FAILED",
                        entity_type="EmailIntake",
                        entity_id=email_uuid,
                        user_id=SYSTEM_USER_ID,
                        metadata={
                            "message_id": message_id,
                            "error": f"Extraction failed: {str(e)}",
                        },
                    )
                    await db.commit()
                continue

            # 4. Process intake, classification, and routing in separate transaction
            async with AsyncSessionLocal() as db:
                intake_repo = EmailIntakeRepository(db)
                audit_service = AuditService(AuditRepository(db))
                self.routing_service.audit_service = audit_service

                # Create intake record in DB
                intake = await intake_repo.create_intake(
                    message_id=message_id,
                    customer_email=customer_email,
                    email_subject=subject,
                    email_body=body_text,
                    raw_content=raw_content,
                    gmail_thread_id=thread_meta.get("gmail_thread_id"),
                    rfc_message_id=thread_meta.get("rfc_message_id"),
                    in_reply_to=thread_meta.get("in_reply_to"),
                    email_references=thread_meta.get("email_references"),
                )
                intake_id = intake.id  # Save primitive ID immediately before commit
                await db.commit()  # commit immediately to reserve the message_id

            # Update metrics
            metrics_manager.increment("emails_processed_total")

            # Perform classification & routing
            async with AsyncSessionLocal() as db:
                intake_repo = EmailIntakeRepository(db)
                audit_service = AuditService(AuditRepository(db))
                self.routing_service.audit_service = audit_service

                # Bind routing service's database layers to the active transaction session
                self.routing_service.payment_upload_service.payment_upload_repository.db = db
                self.routing_service.payment_upload_service.audit_service = (
                    audit_service
                )

                # Reload intake record bound to the session using the saved primitive ID
                intake = await intake_repo.get_by_id(intake_id)
                if not intake:
                    continue

                try:
                    # 5. Classification
                    result = await self.classification_agent.classify(raw_content)
                    intake.classification = result.document_type
                    intake.confidence = result.confidence
                    intake.reasoning = result.model_dump()["reasoning"]

                    await audit_service.log_event(
                        action="EMAIL_CLASSIFIED",
                        entity_type="EmailIntake",
                        entity_id=intake_id,
                        user_id=SYSTEM_USER_ID,
                        metadata={
                            "classification": result.document_type,
                            "confidence": result.confidence,
                        },
                    )

                    # 6. Routing
                    await self.routing_service.route_email(intake)
                    await intake_repo.update_intake(intake)
                    await db.commit()

                    # Mark read in Gmail on successful route/commit
                    self._mark_as_read(service, message_id)
                    logger.info(
                        "Successfully completed intake, classification, and routing for message %s",
                        message_id,
                    )

                except Exception as route_err:
                    # If routing failed (e.g. Dispute Service offline), check if it's a dispute failure
                    await db.rollback()
                    logger.warning(
                        "Routing failed for email %s: %s. Initiating retry task queue.",
                        message_id,
                        route_err,
                    )

                    # Update status to FAILED in a separate transaction and queue Celery retry
                    async with AsyncSessionLocal() as fail_db:
                        fail_repo = EmailIntakeRepository(fail_db)
                        fail_intake = await fail_repo.get_by_id(intake_id)
                        if fail_intake:
                            fail_intake.routing_status = "FAILED"
                            fail_intake.error_message = (
                                f"Routing error: {str(route_err)}"
                            )
                            await fail_repo.update_intake(fail_intake)
                            await fail_db.commit()

                            # If it was a Dispute Service failure, trigger asynchronous Celery retry task
                            if fail_intake.classification == "DISPUTE":
                                from src.background.tasks.email_tasks import (
                                    retry_dispute_case_creation_task,
                                )

                                retry_dispute_case_creation_task.delay(str(intake_id))
                                logger.info(
                                    "Queued async Celery retry task for failed dispute intake: %s",
                                    intake_id,
                                )
                            else:
                                metrics_manager.increment(
                                    "classification_failures_total"
                                )

    def _extract_email_elements(self, service: Any, msg: dict) -> tuple[str, str]:
        """Extracts the email body content and concatenates text from all PDF attachments.

        Args:
            service: Gmail API client.
            msg: The full Gmail message resource dict.

        Returns:
            A tuple (body_text, attachment_text).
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

        # Recursively walk MIME parts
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

        # 1. Resolve email body content
        body_content = ""
        if plain_texts:
            body_content = "\n\n".join(plain_texts).strip()
        elif html_texts:
            body_content = html_texts[0].strip()

        # 2. Process all PDF attachments
        extracted_pdf_texts = []
        if pdf_attachments:
            logger.info("Found %d PDF attachment(s) to extract.", len(pdf_attachments))
            for idx, (filename, attachment_id) in enumerate(pdf_attachments, start=1):
                try:
                    attachment = (
                        service.users()
                        .messages()
                        .attachments()
                        .get(userId="me", messageId=msg["id"], id=attachment_id)
                        .execute()
                    )
                    att_data = attachment.get("data")
                    if att_data:
                        pdf_bytes = base64.urlsafe_b64decode(att_data.encode("UTF-8"))
                        pdf_text = PDFExtractionService.extract_text(pdf_bytes)
                        header = f"ATTACHMENT {idx} ({filename}):"
                        if pdf_text and pdf_text.strip():
                            extracted_pdf_texts.append(f"{header}\n{pdf_text.strip()}")
                        else:
                            extracted_pdf_texts.append(
                                f"{header}\n[PDF attached but text could not be extracted. "
                                f"Use the filename and email subject/body for classification.]"
                            )
                except Exception as e:
                    logger.error("Failed to extract PDF attachment %s: %s", filename, e)
                    raise ValueError(f"ATTACHMENT_DOWNLOAD_FAILED: {str(e)}") from e

        attachments_content = "\n\n".join(extracted_pdf_texts).strip()
        return body_content, attachments_content

    def _mark_as_read(self, service: Any, message_id: str) -> None:
        """Removes the UNREAD label from a message in Gmail."""
        try:
            service.users().messages().batchModify(
                userId="me",
                body={"ids": [message_id], "removeLabelIds": ["UNREAD"]},
            ).execute()
            logger.info("Marked Gmail message %s as read.", message_id)
        except Exception as e:
            logger.error("Failed to mark Gmail message %s as read: %s", message_id, e)
