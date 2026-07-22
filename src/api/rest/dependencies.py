from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.rest.collections_dependencies import (
    get_audit_service,
    get_collection_activity_service,
    get_collection_case_repository,
    get_collection_case_service,
)
from src.config.settings import settings
from src.core.services.audit_service import AuditService
from src.core.services.batch_service import BatchService
from src.core.services.collection_activity_service import CollectionActivityService
from src.core.services.collection_case_service import CollectionCaseService
from src.core.services.customer_service import CustomerService
from src.core.services.document_upload_service import DocumentUploadService
from src.core.services.duplicate_upload_review_service import (
    DuplicateUploadReviewService,
)
from src.core.services.email_classification_agent import EmailIntakeClassificationAgent
from src.core.services.email_intake_service import EmailIntakeService
from src.core.services.email_reader_service import EmailReaderService
from src.core.services.invoice_amendment_service import InvoiceAmendmentService
from src.core.services.invoice_creation_service import InvoiceCreationService
from src.core.services.invoice_domain_service import InvoiceDomainService
from src.core.services.invoice_service import InvoiceService
from src.core.services.po_batch_service import PoBatchService
from src.core.services.grn_batch_service import GrnBatchService
from src.core.services.grn_link_service import GrnLinkService
from src.core.services.grn_service import GrnService
from src.core.services.payment_matching_trigger_service import (
    PaymentMatchingTriggerService,
)
from src.core.services.payment_promise_service import PaymentPromiseService
from src.core.services.payment_service import PaymentService
from src.core.services.payment_upload_service import PaymentUploadService
from src.core.services.po_link_service import PoLinkService
from src.core.services.purchase_order_service import PurchaseOrderService
from src.core.services.review_service import PaymentReviewService, ReviewService
from src.core.services.routing_service import RoutingService
from src.core.services.settlement_service import SettlementService
from src.data.clients.postgres_client import get_async_db
from src.data.repositories.aging_snapshot_repository import AgingSnapshotRepository
from src.data.repositories.audit_repository import AuditRepository
from src.data.repositories.batch_repository import BatchRepository
from src.data.repositories.collection_activity_repository import (
    CollectionActivityRepository,
)
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.data.repositories.customer_credit_repository import CustomerCreditRepository
from src.data.repositories.customer_repository import CustomerRepository
from src.data.repositories.document_upload_repository import DocumentUploadRepository
from src.data.repositories.email_intake_repository import EmailIntakeRepository
from src.data.repositories.grn_batch_repository import GrnBatchRepository
from src.data.repositories.grn_repository import GrnRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.invoice_version_repository import InvoiceVersionRepository
from src.data.repositories.matching_decision_repository import (
    MatchingDecisionRepository,
)
from src.data.repositories.payment_match_repository import PaymentMatchRepository
from src.data.repositories.payment_promise_repository import PaymentPromiseRepository
from src.data.repositories.payment_repository import PaymentRepository
from src.data.repositories.payment_review_queue_repository import (
    PaymentReviewQueueRepository,
)
from src.data.repositories.payment_upload_repository import PaymentUploadRepository
from src.data.repositories.purchase_order_batch_repository import (
    PurchaseOrderBatchRepository,
)
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository
from src.data.repositories.review_repository import ReviewRepository
from src.handlers.http_clients.dispute_service.dispute_service_client import (
    DisputeServiceClient,
)


def get_batch_service(
    db: AsyncSession = Depends(get_async_db),
    audit_service: AuditService = Depends(get_audit_service),
) -> BatchService:
    return BatchService(
        batch_repository=BatchRepository(db=db),
        audit_service=audit_service,
    )


def get_po_batch_service(
    db: AsyncSession = Depends(get_async_db),
    audit_service: AuditService = Depends(get_audit_service),
) -> PoBatchService:
    return PoBatchService(
        batch_repository=PurchaseOrderBatchRepository(db=db),
        audit_service=audit_service,
    )


def get_grn_batch_service(
    db: AsyncSession = Depends(get_async_db),
    audit_service: AuditService = Depends(get_audit_service),
) -> GrnBatchService:
    return GrnBatchService(
        batch_repository=GrnBatchRepository(db=db),
        audit_service=audit_service,
    )


def get_grn_link_service(
    db: AsyncSession = Depends(get_async_db),
) -> GrnLinkService:
    return GrnLinkService(
        grn_repository=GrnRepository(db=db),
        purchase_order_repository=PurchaseOrderRepository(db=db),
    )


def get_grn_service(
    db: AsyncSession = Depends(get_async_db),
) -> GrnService:
    return GrnService(
        grn_repository=GrnRepository(db=db),
        purchase_order_repository=PurchaseOrderRepository(db=db),
    )


def get_po_link_service(
    db: AsyncSession = Depends(get_async_db),
) -> PoLinkService:
    return PoLinkService(
        purchase_order_repository=PurchaseOrderRepository(db=db),
        invoice_repository=InvoiceRepository(db=db),
    )


def get_invoice_creation_service(
    db: AsyncSession = Depends(get_async_db),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
    po_link_service: PoLinkService = Depends(get_po_link_service),
) -> InvoiceCreationService:
    return InvoiceCreationService(
        invoice_repository=InvoiceRepository(db=db),
        collection_case_service=case_service,
        aging_snapshot_repository=AgingSnapshotRepository(db=db),
        po_link_service=po_link_service,
    )


def get_invoice_domain_service(
    db: AsyncSession = Depends(get_async_db),
) -> InvoiceDomainService:
    return InvoiceDomainService(invoice_repository=InvoiceRepository(db=db))


def get_review_service(db: AsyncSession = Depends(get_async_db)) -> ReviewService:
    return ReviewService(review_repository=ReviewRepository(db=db))


def get_duplicate_upload_review_service(
    db: AsyncSession = Depends(get_async_db),
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
    activity_service: CollectionActivityService = Depends(
        get_collection_activity_service
    ),
    audit_service: AuditService = Depends(get_audit_service),
) -> DuplicateUploadReviewService:
    return DuplicateUploadReviewService(
        review_repository=ReviewRepository(db),
        invoice_repository=InvoiceRepository(db),
        batch_repository=BatchRepository(db),
        amendment_service=InvoiceAmendmentService(
            invoice_repository=InvoiceRepository(db),
            invoice_version_repository=InvoiceVersionRepository(db),
            payment_match_repository=PaymentMatchRepository(db),
            collection_case_repository=case_repo,
            collection_case_service=case_service,
            collection_activity_service=activity_service,
            aging_snapshot_repository=AgingSnapshotRepository(db),
            customer_credit_repository=CustomerCreditRepository(db),
            audit_service=audit_service,
        ),
        audit_service=audit_service,
    )


def get_payment_matching_trigger_service(
    db: AsyncSession = Depends(get_async_db),
) -> PaymentMatchingTriggerService:
    payment_upload_repo = PaymentUploadRepository(db=db)
    audit_service = AuditService(audit_repository=AuditRepository(db=db))
    return PaymentMatchingTriggerService(
        payment_upload_repository=payment_upload_repo,
        audit_service=audit_service,
    )


def get_payment_upload_service(
    db: AsyncSession = Depends(get_async_db),
    trigger_service: PaymentMatchingTriggerService = Depends(
        get_payment_matching_trigger_service
    ),
) -> PaymentUploadService:
    payment_upload_repo = PaymentUploadRepository(db=db)
    audit_service = AuditService(audit_repository=AuditRepository(db=db))
    return PaymentUploadService(
        payment_upload_repository=payment_upload_repo,
        matching_trigger_service=trigger_service,
        audit_service=audit_service,
        payment_repository=PaymentRepository(db=db),
        payment_match_repository=PaymentMatchRepository(db=db),
    )


def get_document_upload_service(
    db: AsyncSession = Depends(get_async_db),
    batch_service: BatchService = Depends(get_batch_service),
    po_batch_service: PoBatchService = Depends(get_po_batch_service),
    payment_upload_service: PaymentUploadService = Depends(get_payment_upload_service),
    grn_batch_service: GrnBatchService = Depends(get_grn_batch_service),
) -> DocumentUploadService:
    return DocumentUploadService(
        document_upload_repository=DocumentUploadRepository(db=db),
        batch_service=batch_service,
        po_batch_service=po_batch_service,
        payment_upload_service=payment_upload_service,
        grn_batch_service=grn_batch_service,
    )


def get_email_reader_service(
    payment_upload_service: PaymentUploadService = Depends(get_payment_upload_service),
) -> EmailReaderService:
    return EmailReaderService(
        payment_upload_service=payment_upload_service,
        settings=settings,
    )


def get_payment_review_service(
    db: AsyncSession = Depends(get_async_db),
) -> PaymentReviewService:
    payment_repo = PaymentRepository(db)
    payment_upload_repo = PaymentUploadRepository(db)
    payment_match_repo = PaymentMatchRepository(db)
    customer_credit_repo = CustomerCreditRepository(db)
    matching_decision_repo = MatchingDecisionRepository(db)
    invoice_repo = InvoiceRepository(db)
    payment_review_repo = PaymentReviewQueueRepository(db)
    audit_repo = AuditRepository(db)

    invoice_domain_service = InvoiceDomainService(invoice_repo)
    audit_service = AuditService(audit_repo)

    settlement_service = SettlementService(
        payment_repository=payment_repo,
        invoice_repository=invoice_repo,
        payment_match_repository=payment_match_repo,
        customer_credit_repository=customer_credit_repo,
        matching_decision_repository=matching_decision_repo,
        invoice_domain_service=invoice_domain_service,
        audit_service=audit_service,
    )

    customer_repo = CustomerRepository(db)

    return PaymentReviewService(
        payment_review_repository=payment_review_repo,
        payment_repository=payment_repo,
        payment_upload_repository=payment_upload_repo,
        settlement_service=settlement_service,
        audit_service=audit_service,
        customer_repository=customer_repo,
    )


def get_invoice_service(db: AsyncSession = Depends(get_async_db)) -> InvoiceService:
    return InvoiceService(
        invoice_repository=InvoiceRepository(db=db),
        purchase_order_repository=PurchaseOrderRepository(db=db),
    )


def get_purchase_order_service(
    db: AsyncSession = Depends(get_async_db),
) -> PurchaseOrderService:
    return PurchaseOrderService(
        purchase_order_repository=PurchaseOrderRepository(db=db),
        invoice_repository=InvoiceRepository(db=db),
    )


def get_invoice_amendment_service(
    db: AsyncSession = Depends(get_async_db),
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
    case_service: CollectionCaseService = Depends(get_collection_case_service),
    activity_service: CollectionActivityService = Depends(
        get_collection_activity_service
    ),
    audit_service: AuditService = Depends(get_audit_service),
) -> InvoiceAmendmentService:
    return InvoiceAmendmentService(
        invoice_repository=InvoiceRepository(db),
        invoice_version_repository=InvoiceVersionRepository(db),
        payment_match_repository=PaymentMatchRepository(db),
        collection_case_repository=case_repo,
        collection_case_service=case_service,
        collection_activity_service=activity_service,
        aging_snapshot_repository=AgingSnapshotRepository(db),
        customer_credit_repository=CustomerCreditRepository(db),
        audit_service=audit_service,
    )


def get_customer_service(db: AsyncSession = Depends(get_async_db)) -> CustomerService:
    return CustomerService(
        customer_repository=CustomerRepository(db),
        invoice_repository=InvoiceRepository(db),
        payment_repository=PaymentRepository(db),
        credit_repository=CustomerCreditRepository(db),
    )


def get_payment_service(db: AsyncSession = Depends(get_async_db)) -> PaymentService:
    return PaymentService(payment_repository=PaymentRepository(db))


def build_email_intake_service(db: AsyncSession) -> EmailIntakeService:
    payment_repo = PaymentUploadRepository(db)
    audit_service = AuditService(AuditRepository(db))
    trigger_service = PaymentMatchingTriggerService(
        payment_upload_repository=payment_repo,
        audit_service=audit_service,
    )
    upload_service = PaymentUploadService(
        payment_upload_repository=payment_repo,
        matching_trigger_service=trigger_service,
        audit_service=audit_service,
    )
    agent = EmailIntakeClassificationAgent()
    client = DisputeServiceClient()
    case_repo = CollectionCaseRepository(db)
    activity_service = CollectionActivityService(CollectionActivityRepository(db))
    promise_service = PaymentPromiseService(
        promise_repo=PaymentPromiseRepository(db),
        case_repo=case_repo,
        activity_service=activity_service,
        audit_service=audit_service,
    )
    routing = RoutingService(
        payment_upload_service=upload_service,
        dispute_service_client=client,
        audit_service=audit_service,
        invoice_repository=InvoiceRepository(db),
        case_repository=case_repo,
        promise_service=promise_service,
    )
    return EmailIntakeService(
        classification_agent=agent,
        routing_service=routing,
        intake_repository=EmailIntakeRepository(db),
    )


def get_email_intake_service(
    db: AsyncSession = Depends(get_async_db),
) -> EmailIntakeService:
    return build_email_intake_service(db)


def get_payment_repository(
    db: AsyncSession = Depends(get_async_db),
) -> PaymentRepository:
    return PaymentRepository(db)


def get_customer_repository(
    db: AsyncSession = Depends(get_async_db),
) -> CustomerRepository:
    return CustomerRepository(db)


def get_customer_credit_repository(
    db: AsyncSession = Depends(get_async_db),
) -> CustomerCreditRepository:
    return CustomerCreditRepository(db)
