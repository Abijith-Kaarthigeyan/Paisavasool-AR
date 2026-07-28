from datetime import date, datetime
from uuid import UUID

from src.core.exceptions.business_exceptions import ReminderGenerationException
from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.gmail_send_service import GmailSendException, GmailSendService
from src.data.models.postgres.reminder_history import ReminderHistory
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.reminder_history_repository import ReminderHistoryRepository
from src.data.repositories.reminder_template_repository import (
    ReminderTemplateRepository,
)


class ReminderService:
    """Service to handle reminder eligibility and generation."""

    def __init__(
        self,
        case_repo: CollectionCaseRepository,
        template_repo: ReminderTemplateRepository,
        history_repo: ReminderHistoryRepository,
        activity_service: CollectionActivityService,
        audit_service: AuditService,
        gmail_send_service: GmailSendService,
    ):
        self.case_repo = case_repo
        self.template_repo = template_repo
        self.history_repo = history_repo
        self.activity_service = activity_service
        self.audit_service = audit_service
        self.gmail_send_service = gmail_send_service

    async def check_eligibility(
        self, collection_case_id: UUID, current_date: date
    ) -> bool:
        """Evaluate if a collection case is currently eligible for a new reminder.

        Args:
            collection_case_id: The collection case ID.
            current_date: The date of evaluation.

        Returns:
            True if eligible, False otherwise.
        """
        case = await self.case_repo.get_by_id(collection_case_id)
        if not case:
            return False

        # Rule 1: Collection Status must be OPEN, IN_PROGRESS, or ESCALATED (to send reminders for overdue/escalated cases)
        # And NOT in CLOSED, DISPUTED
        if case.status in ("CLOSED", "DISPUTED"):
            return False
        if case.status not in ("OPEN", "IN_PROGRESS", "ESCALATED"):
            return False

        # Rule 2: Invoice Status must be PENDING or PARTIALLY_PAID
        if case.invoice.status not in ("PENDING", "PARTIALLY_PAID"):
            return False

        # Rule 3: Outstanding amount must be > 0
        if float(case.invoice.outstanding_amount) <= 0:
            return False

        # Promise Check: If promised, suspend reminders
        if case.status == "PROMISED":
            return False

        # Frequency checks:
        # 0-30    -> every 14 days
        # 31-60   -> every 7 days
        # 61-90   -> every 5 days
        # 90_PLUS -> every 3 days
        bucket = case.aging_bucket
        if bucket == "CURRENT":
            # No reminders for CURRENT bucket
            return False

        interval_days = 9999
        if bucket == "0-30":
            interval_days = 14
        elif bucket == "31-60":
            interval_days = 7
        elif bucket == "61-90":
            interval_days = 5
        elif bucket == "90_PLUS":
            interval_days = 3

        # Check most recent reminder
        last_reminder = await self.history_repo.get_most_recent_for_case(case.id)
        if last_reminder:
            # If last reminder was sent/pending within the interval, not eligible
            days_passed = (current_date - last_reminder.scheduled_at.date()).days
            if days_passed < interval_days:
                return False

        return True

    async def generate_reminder(
        self, collection_case_id: UUID, current_datetime: datetime
    ) -> ReminderHistory | None:
        """Generate a new reminder for a case if eligible.

        Args:
            collection_case_id: The collection case ID.
            current_datetime: The date/time of reminder generation.

        Returns:
            The created ReminderHistory or None if not eligible.
        """
        is_eligible = await self.check_eligibility(
            collection_case_id, current_datetime.date()
        )
        if not is_eligible:
            return None

        case = await self.case_repo.get_by_id(collection_case_id)
        if not case:
            return None

        # Fetch template for aging bucket
        template = await self.template_repo.get_by_bucket(case.aging_bucket)
        if not template:
            raise ReminderGenerationException(
                f"No template found for aging bucket: {case.aging_bucket}"
            )

        # Calculate sequential reminder number:
        # count of reminder_history where collection_case_id = case and status IN (SENT, PENDING) + 1
        rem_count = await self.history_repo.get_reminder_count(case.id)
        reminder_number = rem_count + 1

        # Retrieve email contact info from Customer (or fallback)
        sent_to = case.customer.email or "collections-fallback@paisavasool.com"

        # Formulate body and subject
        # Note: We can format variables if needed, but standard template content is fine.
        subject = template.subject
        body = template.body

        reminder = await self.history_repo.create_reminder(
            collection_case_id=case.id,
            template_id=template.id,
            reminder_number=reminder_number,
            subject=subject,
            body=body,
            status="PENDING",
            scheduled_at=current_datetime,
            sent_to=sent_to,
        )

        try:
            send_result = await self.gmail_send_service.send_email(
                to=sent_to,
                subject=subject,
                body=body,
            )
        except GmailSendException:
            reminder.status = "FAILED"
            await self.history_repo.update_reminder(reminder)
            return reminder

        if send_result.sent:
            reminder.status = "SENT"
            reminder.sent_at = current_datetime
            reminder.gmail_message_id = send_result.gmail_message_id
            reminder.gmail_thread_id = send_result.gmail_thread_id
            reminder.rfc_message_id = send_result.rfc_message_id
            await self.history_repo.update_reminder(reminder)

            await self.activity_service.create_activity(
                collection_case_id=case.id,
                activity_type="EMAIL_SENT",
                notes=f"Reminder #{reminder_number} sent to {sent_to}.",
            )

            await self.audit_service.log_event(
                action="EMAIL_SENT",
                entity_type="CollectionCase",
                entity_id=case.id,
                user_id=UUID("00000000-0000-0000-0000-000000000001"),
                metadata={
                    "reminder_number": reminder_number,
                    "sent_to": sent_to,
                    "gmail_message_id": send_result.gmail_message_id,
                },
            )

        return reminder

    async def cancel_pending_reminders(self, collection_case_id: UUID) -> int:
        """Cancel all pending reminders for a collection case.

        Args:
            collection_case_id: The collection case ID.

        Returns:
            Number of reminders cancelled.
        """
        return await self.history_repo.cancel_pending_reminders(collection_case_id)

    async def list_reminder_history(self) -> list[ReminderHistory]:
        return await self.history_repo.list_all()
