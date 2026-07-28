"""HTTP API tests for purchase order list/detail/items/invoices and manual link."""

import os
from datetime import date, timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from main import app
from src.data.clients.postgres_client import get_async_db
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.models.postgres.purchase_order import PurchaseOrder
from src.data.models.postgres.purchase_order_item import PurchaseOrderItem
from src.data.models.postgres.user_mapping import RoleMapping, UserMapping
from src.schemas.auth import RoleName, TokenPayload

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

MOCK_MANAGER = TokenPayload(
    sub=uuid4(),
    email="po-api-manager@paisavasool.com",
    role=RoleName.FINANCE_MANAGER,
    is_active=True,
)


@pytest.fixture
async def db_session():
    async with TestSessionLocal() as session, session.begin():

        async def mock_commit():
            await session.flush()

        session.commit = mock_commit
        yield session
        await session.rollback()


@pytest.fixture(autouse=True)
def override_db_dependency(db_session):
    async def _override_db():
        yield db_session

    app.dependency_overrides[get_async_db] = _override_db
    yield
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def mock_jwt_auth():
    from unittest.mock import MagicMock, patch

    import httpx

    from src.config.settings import settings

    original_get = httpx.AsyncClient.get

    mock_me_response = MagicMock()
    mock_me_response.status_code = 200
    mock_me_response.json.return_value = {
        "id": str(MOCK_MANAGER.sub),
        "email": MOCK_MANAGER.email,
        "role": {"role_name": "FINANCE_MANAGER"},
        "is_active": True,
    }

    async def mock_get_impl(self, url, *args, **kwargs):
        if str(url).startswith(settings.AUTH_SERVICE_URL):
            return mock_me_response
        return await original_get(self, url, *args, **kwargs)

    with patch("httpx.AsyncClient.get", new=mock_get_impl):
        yield


@pytest.fixture
async def seed_po_api_data(db_session: AsyncSession):
    from datetime import datetime

    from sqlalchemy import select

    res_mgr = await db_session.execute(
        select(RoleMapping).where(RoleMapping.role_name == "FINANCE_MANAGER")
    )
    role_mgr = res_mgr.scalar_one_or_none()
    if not role_mgr:
        role_mgr = RoleMapping(
            id=uuid4(),
            role_name="FINANCE_MANAGER",
            description="Finance Manager",
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        db_session.add(role_mgr)
        await db_session.flush()

    res_user = await db_session.execute(
        select(UserMapping).where(UserMapping.email == MOCK_MANAGER.email)
    )
    existing_user = res_user.scalar_one_or_none()
    if existing_user:
        await db_session.delete(existing_user)
        await db_session.flush()

    mgr_user = UserMapping(
        id=MOCK_MANAGER.sub,
        email=MOCK_MANAGER.email,
        first_name="PO",
        last_name="Manager",
        password_hash="mock",
        role_id=role_mgr.id,
        is_active=True,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    db_session.add(mgr_user)
    await db_session.flush()

    cust_a = Customer(
        customer_code=f"CUST-PO-A-{uuid4().hex[:6]}",
        customer_name="PO API CLIENT A",
    )
    cust_b = Customer(
        customer_code=f"CUST-PO-B-{uuid4().hex[:6]}",
        customer_name="PO API CLIENT B",
    )
    db_session.add_all([cust_a, cust_b])
    await db_session.flush()

    po_open = PurchaseOrder(
        po_number=f"PO-OPEN-{uuid4().hex[:6]}",
        customer_id=cust_a.id,
        po_date=date.today(),
        requested_delivery_date=date.today(),
        currency="INR",
        subtotal_amount=5000.0,
        tax_amount=0.0,
        total_amount=5000.0,
        status="OPEN",
    )
    po_linked = PurchaseOrder(
        po_number=f"PO-LINKED-{uuid4().hex[:6]}",
        customer_id=cust_a.id,
        po_date=date.today(),
        currency="INR",
        subtotal_amount=3000.0,
        tax_amount=0.0,
        total_amount=3000.0,
        status="OPEN",
    )
    db_session.add_all([po_open, po_linked])
    await db_session.flush()

    po_item = PurchaseOrderItem(
        po_id=po_open.id,
        description="Widget",
        quantity=10.0,
        unit_price=500.0,
        amount=5000.0,
    )
    db_session.add(po_item)
    await db_session.flush()

    batch = InvoiceUploadBatch(
        file_name="po-api-invoices.zip",
        total_files=1,
        processed_files=1,
        success_count=1,
        failed_count=0,
        status="COMPLETED",
        uploaded_by=uuid4(),
    )
    db_session.add(batch)
    await db_session.flush()

    today = date.today()
    inv_linked = Invoice(
        invoice_number=f"INV-LINKED-{uuid4().hex[:6]}",
        customer_id=cust_a.id,
        invoice_date=today,
        due_date=today + timedelta(days=30),
        currency="INR",
        subtotal_amount=3000.0,
        tax_amount=0.0,
        total_amount=3000.0,
        outstanding_amount=3000.0,
        status="PENDING",
        batch_id=batch.id,
        po_number=po_linked.po_number,
        po_id=po_linked.id,
    )
    inv_unlinked = Invoice(
        invoice_number=f"INV-UNLINKED-{uuid4().hex[:6]}",
        customer_id=cust_a.id,
        invoice_date=today,
        due_date=today + timedelta(days=30),
        currency="INR",
        subtotal_amount=3000.0,
        tax_amount=0.0,
        total_amount=3000.0,
        outstanding_amount=3000.0,
        status="PENDING",
        batch_id=batch.id,
        po_number=po_linked.po_number,
    )
    inv_other_customer = Invoice(
        invoice_number=f"INV-OTHER-{uuid4().hex[:6]}",
        customer_id=cust_b.id,
        invoice_date=today,
        due_date=today + timedelta(days=30),
        currency="INR",
        subtotal_amount=1000.0,
        tax_amount=0.0,
        total_amount=1000.0,
        outstanding_amount=1000.0,
        status="PENDING",
        batch_id=batch.id,
        po_number=po_linked.po_number,
    )
    db_session.add_all([inv_linked, inv_unlinked, inv_other_customer])
    await db_session.flush()

    return {
        "customer_a": cust_a,
        "customer_b": cust_b,
        "po_open": po_open,
        "po_linked": po_linked,
        "po_item": po_item,
        "inv_linked": inv_linked,
        "inv_unlinked": inv_unlinked,
        "inv_other_customer": inv_other_customer,
    }


AUTH_HEADERS = {"Authorization": "Bearer mock-token"}


@pytest.mark.asyncio
async def test_list_purchase_orders_filters(seed_po_api_data):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/api/v1/purchase-orders",
            params={"customer_id": str(seed_po_api_data["customer_a"].id)},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    body = response.json()
    po_by_number = {po["po_number"]: po for po in body["purchase_orders"]}
    assert seed_po_api_data["po_open"].po_number in po_by_number
    assert seed_po_api_data["po_linked"].po_number in po_by_number
    assert (
        po_by_number[seed_po_api_data["po_open"].po_number]["linked_invoice_count"] == 0
    )
    assert (
        po_by_number[seed_po_api_data["po_linked"].po_number]["linked_invoice_count"]
        == 1
    )
    assert po_by_number[seed_po_api_data["po_open"].po_number]["linked_grn_count"] == 0
    assert (
        po_by_number[seed_po_api_data["po_linked"].po_number]["linked_grn_count"] == 0
    )


@pytest.mark.asyncio
async def test_list_purchase_orders_search_by_po_number(seed_po_api_data):
    po_number = seed_po_api_data["po_open"].po_number
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/api/v1/purchase-orders",
            params={"search": po_number},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    body = response.json()
    assert len(body["purchase_orders"]) == 1
    assert body["purchase_orders"][0]["po_number"] == po_number


@pytest.mark.asyncio
async def test_get_purchase_order_detail(seed_po_api_data):
    po_id = seed_po_api_data["po_open"].id
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            f"/api/v1/purchase-orders/{po_id}",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(po_id)
    assert body["customer"]["customer_name"] == "PO API CLIENT A"
    assert body["has_source_pdf"] is False
    assert "source_file_path" not in body
    assert body["requested_delivery_date"] == str(
        seed_po_api_data["po_open"].requested_delivery_date
    )


@pytest.mark.asyncio
async def test_get_source_pdf_streams_inline(
    seed_po_api_data, db_session: AsyncSession, tmp_path, monkeypatch
):
    from src.config.settings import settings

    monkeypatch.setattr(settings, "STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "PO_DOCUMENT_STORAGE_DIR", str(tmp_path))

    po = seed_po_api_data["po_open"]
    relative_path = f"{po.id}/source-po.pdf"
    pdf_bytes = b"%PDF-1.4 source-po-test"
    (tmp_path / str(po.id)).mkdir(parents=True, exist_ok=True)
    (tmp_path / relative_path).write_bytes(pdf_bytes)

    po.source_file_path = relative_path
    po.source_file_name = "source-po.pdf"
    await db_session.flush()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        detail = await client.get(
            f"/api/v1/purchase-orders/{po.id}",
            headers=AUTH_HEADERS,
        )
        pdf_response = await client.get(
            f"/api/v1/purchase-orders/{po.id}/source-pdf",
            headers=AUTH_HEADERS,
        )

    assert detail.status_code == 200
    assert detail.json()["has_source_pdf"] is True
    assert pdf_response.status_code == 200
    assert pdf_response.headers["content-type"].startswith("application/pdf")
    assert (
        'inline; filename="source-po.pdf"'
        in pdf_response.headers["content-disposition"]
    )
    assert pdf_response.content == pdf_bytes


@pytest.mark.asyncio
async def test_get_source_pdf_missing_returns_404(seed_po_api_data):
    po_id = seed_po_api_data["po_open"].id
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            f"/api/v1/purchase-orders/{po_id}/source-pdf",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_purchase_order_items(seed_po_api_data):
    po_id = seed_po_api_data["po_open"].id
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            f"/api/v1/purchase-orders/{po_id}/items",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    items = response.json()
    assert len(items) == 1
    assert items[0]["description"] == "Widget"


@pytest.mark.asyncio
async def test_get_purchase_order_invoices(seed_po_api_data):
    po_id = seed_po_api_data["po_linked"].id
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            f"/api/v1/purchase-orders/{po_id}/invoices",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    invoices = response.json()["invoices"]
    assert len(invoices) == 1
    assert invoices[0]["id"] == str(seed_po_api_data["inv_linked"].id)


@pytest.mark.asyncio
async def test_manual_link_invoice_success(seed_po_api_data):
    po_id = seed_po_api_data["po_linked"].id
    invoice_id = seed_po_api_data["inv_unlinked"].id
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/v1/purchase-orders/{po_id}/link-invoice",
            json={"invoice_id": str(invoice_id)},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    body = response.json()
    assert body["po_id"] == str(po_id)
    assert body["invoice_id"] == str(invoice_id)
    assert body["linked"] is True
    assert body["po_status"] == "FULLY_INVOICED"


@pytest.mark.asyncio
async def test_manual_link_rejects_customer_mismatch(seed_po_api_data):
    po_id = seed_po_api_data["po_linked"].id
    invoice_id = seed_po_api_data["inv_other_customer"].id
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/v1/purchase-orders/{po_id}/link-invoice",
            json={"invoice_id": str(invoice_id)},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 400
    assert "different customers" in response.json()["error"]["message"].lower()


@pytest.mark.asyncio
async def test_invoice_detail_includes_purchase_order_summary(seed_po_api_data):
    invoice_id = seed_po_api_data["inv_linked"].id
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            f"/api/v1/invoices/{invoice_id}",
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    body = response.json()
    assert body["purchase_order"] is not None
    assert body["purchase_order"]["id"] == str(seed_po_api_data["po_linked"].id)
    assert (
        body["purchase_order"]["po_number"] == seed_po_api_data["po_linked"].po_number
    )


@pytest.mark.asyncio
async def test_invoice_list_omits_purchase_order_summary(seed_po_api_data):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/api/v1/invoices",
            params={"customer_id": str(seed_po_api_data["customer_a"].id)},
            headers=AUTH_HEADERS,
        )

    assert response.status_code == 200
    for invoice in response.json()["invoices"]:
        assert invoice.get("purchase_order") is None
