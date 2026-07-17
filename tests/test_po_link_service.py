"""Tests for invoice PO number persistence and PoLinkService linking."""

import os
from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.services.invoice_creation_service import InvoiceCreationService
from src.core.services.po_link_service import PoLinkService
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.models.postgres.purchase_order import PurchaseOrder
from src.data.repositories.invoice_repository import InvoiceRepository
from src.data.repositories.purchase_order_repository import PurchaseOrderRepository

TEST_DB_URL = os.getenv(
    "TEST_DB_URL",
    "postgresql+asyncpg://paisavasool:paisavasool@127.0.0.1:5432/paisavasool",
)
test_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@pytest.fixture
async def db_session():
    async with TestSessionLocal() as session, session.begin():
        yield session
        await session.rollback()


def build_invoice_creation_service(db: AsyncSession) -> InvoiceCreationService:
    po_repo = PurchaseOrderRepository(db)
    return InvoiceCreationService(
        invoice_repository=InvoiceRepository(db),
        po_link_service=PoLinkService(po_repo),
    )


async def _seed_customer_and_batch(db_session: AsyncSession):
    cust = Customer(
        customer_code=f"CUST-PO-{uuid4().hex[:8]}",
        customer_name="PO LINK TEST CORP",
    )
    db_session.add(cust)
    await db_session.flush()

    batch = InvoiceUploadBatch(
        file_name="po_link_invoices.zip",
        total_files=1,
        processed_files=0,
        success_count=0,
        failed_count=0,
        status="PROCESSING",
        uploaded_by=uuid4(),
    )
    db_session.add(batch)
    await db_session.flush()
    return cust, batch


async def _seed_purchase_order(
    db_session: AsyncSession,
    *,
    customer_id,
    po_number: str,
) -> PurchaseOrder:
    po = PurchaseOrder(
        po_number=po_number,
        customer_id=customer_id,
        po_date=date.today(),
        currency="INR",
        subtotal_amount=1000.0,
        tax_amount=0.0,
        total_amount=1000.0,
        status="OPEN",
    )
    db_session.add(po)
    await db_session.flush()
    return po


@pytest.mark.asyncio
async def test_create_invoice_links_when_po_preexists(db_session: AsyncSession):
    cust, batch = await _seed_customer_and_batch(db_session)
    po = await _seed_purchase_order(
        db_session, customer_id=cust.id, po_number="PO-1001"
    )
    service = build_invoice_creation_service(db_session)
    today = date.today()

    invoice = await service.create_invoice(
        invoice_number=f"INV-PO-LINK-{uuid4().hex[:6]}",
        customer_id=cust.id,
        invoice_date=today,
        due_date=today + timedelta(days=30),
        currency="INR",
        subtotal_amount=1000.0,
        tax_amount=0.0,
        total_amount=1000.0,
        batch_id=batch.id,
        po_number="PO-1001",
    )

    assert invoice.po_number == "PO-1001"
    assert invoice.po_id == po.id

    await db_session.refresh(po)
    assert po.status == "FULLY_INVOICED"


@pytest.mark.asyncio
async def test_create_invoice_partial_when_amount_below_po(db_session: AsyncSession):
    cust, batch = await _seed_customer_and_batch(db_session)
    po = await _seed_purchase_order(
        db_session, customer_id=cust.id, po_number="PO-PARTIAL"
    )
    service = build_invoice_creation_service(db_session)
    today = date.today()

    invoice = await service.create_invoice(
        invoice_number=f"INV-PO-PARTIAL-{uuid4().hex[:6]}",
        customer_id=cust.id,
        invoice_date=today,
        due_date=today + timedelta(days=30),
        currency="INR",
        subtotal_amount=400.0,
        tax_amount=0.0,
        total_amount=400.0,
        batch_id=batch.id,
        po_number="PO-PARTIAL",
    )

    assert invoice.po_id == po.id
    await db_session.refresh(po)
    assert po.status == "PARTIALLY_INVOICED"


@pytest.mark.asyncio
async def test_create_invoices_rollup_to_fully_invoiced(db_session: AsyncSession):
    cust, batch = await _seed_customer_and_batch(db_session)
    po = await _seed_purchase_order(
        db_session, customer_id=cust.id, po_number="PO-ROLLUP"
    )
    service = build_invoice_creation_service(db_session)
    today = date.today()

    first = await service.create_invoice(
        invoice_number=f"INV-PO-ROLLUP-1-{uuid4().hex[:6]}",
        customer_id=cust.id,
        invoice_date=today,
        due_date=today + timedelta(days=30),
        currency="INR",
        subtotal_amount=400.0,
        tax_amount=0.0,
        total_amount=400.0,
        batch_id=batch.id,
        po_number="PO-ROLLUP",
    )
    await db_session.refresh(po)
    assert first.po_id == po.id
    assert po.status == "PARTIALLY_INVOICED"

    second = await service.create_invoice(
        invoice_number=f"INV-PO-ROLLUP-2-{uuid4().hex[:6]}",
        customer_id=cust.id,
        invoice_date=today,
        due_date=today + timedelta(days=30),
        currency="INR",
        subtotal_amount=600.0,
        tax_amount=0.0,
        total_amount=600.0,
        batch_id=batch.id,
        po_number="PO-ROLLUP",
    )
    await db_session.refresh(po)
    assert second.po_id == po.id
    assert po.status == "FULLY_INVOICED"


@pytest.mark.asyncio
async def test_create_invoice_no_link_when_po_missing(db_session: AsyncSession):
    cust, batch = await _seed_customer_and_batch(db_session)
    service = build_invoice_creation_service(db_session)
    today = date.today()

    invoice = await service.create_invoice(
        invoice_number=f"INV-PO-MISSING-{uuid4().hex[:6]}",
        customer_id=cust.id,
        invoice_date=today,
        due_date=today + timedelta(days=30),
        currency="INR",
        subtotal_amount=500.0,
        tax_amount=0.0,
        total_amount=500.0,
        batch_id=batch.id,
        po_number="PO-NOT-FOUND",
    )

    assert invoice.po_number == "PO-NOT-FOUND"
    assert invoice.po_id is None


@pytest.mark.asyncio
async def test_create_invoice_no_link_when_po_number_absent(db_session: AsyncSession):
    cust, batch = await _seed_customer_and_batch(db_session)
    service = build_invoice_creation_service(db_session)
    today = date.today()

    invoice = await service.create_invoice(
        invoice_number=f"INV-NO-PO-{uuid4().hex[:6]}",
        customer_id=cust.id,
        invoice_date=today,
        due_date=today + timedelta(days=30),
        currency="INR",
        subtotal_amount=500.0,
        tax_amount=0.0,
        total_amount=500.0,
        batch_id=batch.id,
    )

    assert invoice.po_number is None
    assert invoice.po_id is None
