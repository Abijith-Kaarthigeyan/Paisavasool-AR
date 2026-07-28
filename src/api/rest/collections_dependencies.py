from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.services.audit_service import AuditService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_analytics_service import CollectionAnalyticsService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.dispute_integration import DisputeIntegrationService
from src.core.services.escalation_service import EscalationService
from src.core.services.gmail_send_service import GmailSendService
from src.core.services.payment_promise_service import PaymentPromiseService
from src.core.services.reminder_service import ReminderService
from src.data.clients.postgres_client import get_async_db
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.collection_activity_repository import (
    CollectionActivityRepository,
)
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.payment_promise_repository import PaymentPromiseRepository
from src.data.repositories.reminder_history_repository import ReminderHistoryRepository
from src.data.repositories.reminder_template_repository import (
    ReminderTemplateRepository,
)
from src.data.repositories.user_repository import UserRepository


def get_user_repository(db: AsyncSession = Depends(get_async_db)) -> UserRepository:
    return UserRepository(db)


def get_collection_case_repository(
    db: AsyncSession = Depends(get_async_db),
) -> CollectionCaseRepository:
    return CollectionCaseRepository(db)


def get_collection_activity_repository(
    db: AsyncSession = Depends(get_async_db),
) -> CollectionActivityRepository:
    return CollectionActivityRepository(db)


def get_payment_promise_repository(
    db: AsyncSession = Depends(get_async_db),
) -> PaymentPromiseRepository:
    return PaymentPromiseRepository(db)


def get_reminder_template_repository(
    db: AsyncSession = Depends(get_async_db),
) -> ReminderTemplateRepository:
    return ReminderTemplateRepository(db)


def get_reminder_history_repository(
    db: AsyncSession = Depends(get_async_db),
) -> ReminderHistoryRepository:
    return ReminderHistoryRepository(db)


def get_audit_repository(db: AsyncSession = Depends(get_async_db)) -> AuditRepository:
    return AuditRepository(db)


def get_collection_activity_service(
    activity_repo: CollectionActivityRepository = Depends(
        get_collection_activity_repository
    ),
) -> CollectionActivityService:
    return CollectionActivityService(activity_repo)


def get_audit_service(
    audit_repo: AuditRepository = Depends(get_audit_repository),
) -> AuditService:
    return AuditService(audit_repo)


def get_gmail_send_service() -> GmailSendService:
    return GmailSendService()


def get_reminder_service(
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
    template_repo: ReminderTemplateRepository = Depends(
        get_reminder_template_repository
    ),
    history_repo: ReminderHistoryRepository = Depends(get_reminder_history_repository),
    activity_service: CollectionActivityService = Depends(
        get_collection_activity_service
    ),
    audit_service: AuditService = Depends(get_audit_service),
    gmail_send_service: GmailSendService = Depends(get_gmail_send_service),
) -> ReminderService:
    return ReminderService(
        case_repo=case_repo,
        template_repo=template_repo,
        history_repo=history_repo,
        activity_service=activity_service,
        audit_service=audit_service,
        gmail_send_service=gmail_send_service,
    )


def get_escalation_service(
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
    user_repo: UserRepository = Depends(get_user_repository),
    activity_service: CollectionActivityService = Depends(
        get_collection_activity_service
    ),
    audit_service: AuditService = Depends(get_audit_service),
) -> EscalationService:
    return EscalationService(
        case_repo=case_repo,
        user_repo=user_repo,
        activity_service=activity_service,
        audit_service=audit_service,
    )


def get_collection_case_service(
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
    user_repo: UserRepository = Depends(get_user_repository),
    activity_service: CollectionActivityService = Depends(
        get_collection_activity_service
    ),
    reminder_service: ReminderService = Depends(get_reminder_service),
    audit_service: AuditService = Depends(get_audit_service),
) -> CollectionCaseService:
    return CollectionCaseService(
        case_repo=case_repo,
        user_repo=user_repo,
        activity_service=activity_service,
        reminder_service=reminder_service,
        audit_service=audit_service,
    )


def get_payment_promise_service(
    promise_repo: PaymentPromiseRepository = Depends(get_payment_promise_repository),
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
    activity_service: CollectionActivityService = Depends(
        get_collection_activity_service
    ),
    audit_service: AuditService = Depends(get_audit_service),
) -> PaymentPromiseService:
    return PaymentPromiseService(
        promise_repo=promise_repo,
        case_repo=case_repo,
        activity_service=activity_service,
        audit_service=audit_service,
    )


def get_dispute_integration_service(
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
    activity_service: CollectionActivityService = Depends(
        get_collection_activity_service
    ),
    reminder_service: ReminderService = Depends(get_reminder_service),
) -> DisputeIntegrationService:
    return DisputeIntegrationService(
        case_repo=case_repo,
        activity_service=activity_service,
        reminder_service=reminder_service,
    )


def get_collection_analytics_service(
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
) -> CollectionAnalyticsService:
    return CollectionAnalyticsService(case_repository=case_repo)
