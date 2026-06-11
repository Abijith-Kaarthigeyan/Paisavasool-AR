from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.services.batch_service import BatchService
from src.core.services.invoice_creation_service import InvoiceCreationService
from src.core.services.invoice_domain_service import InvoiceDomainService
from src.core.services.review_service import ReviewService
from src.data.clients.postgres_client import get_async_db
from src.data.repositories.batch_repository import BatchRepository
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.review_repository import ReviewRepository


def get_batch_service(db: AsyncSession = Depends(get_async_db)) -> BatchService:
    return BatchService(batch_repository=BatchRepository(db=db))


def get_invoice_creation_service(
    db: AsyncSession = Depends(get_async_db),
) -> InvoiceCreationService:
    return InvoiceCreationService(invoice_repository=InvoiceRepository(db=db))


def get_invoice_domain_service(
    db: AsyncSession = Depends(get_async_db),
) -> InvoiceDomainService:
    return InvoiceDomainService(invoice_repository=InvoiceRepository(db=db))


def get_review_service(db: AsyncSession = Depends(get_async_db)) -> ReviewService:
    return ReviewService(review_repository=ReviewRepository(db=db))
