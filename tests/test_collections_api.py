from datetime import date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from main import app
from src.core.security.dependencies import get_current_user
from src.data.clients.postgres_client import get_async_db
from src.data.models.postgres.collection_case import CollectionCase
from src.data.models.postgres.customer import Customer
from src.data.models.postgres.invoice import Invoice
from src.data.models.postgres.invoice_upload_batch import InvoiceUploadBatch
from src.data.models.postgres.user_mapping import RoleMapping, UserMapping
from src.schemas.auth import RoleName, TokenPayload

TEST_DB_URL = "postgresql+asyncpg://paisavasool:paisavasool@127.0.0.1:5432/paisavasool"
test_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

# Mock users
MOCK_MANAGER = TokenPayload(
    sub=UUID("00000000-0000-0000-0000-000000000101"),
    email="manager@paisavasool.com",
    role=RoleName.FINANCE_MANAGER,
    is_active=True,
)

MOCK_ASSOCIATE = TokenPayload(
    sub=UUID("00000000-0000-0000-0000-000000000102"),
    email="associate@paisavasool.com",
    role=RoleName.FINANCE_ASSOCIATE,
    is_active=True,
)


@pytest.fixture
async def db_session():
    """Provides an isolated database session for API testing."""
    async with TestSessionLocal() as session, session.begin():
        # Mock commit to prevent actual database commit and ensure rollbacks work
        async def mock_commit():
            await session.flush()

        session.commit = mock_commit

        yield session
        await session.rollback()


@pytest.fixture(autouse=True)
def override_db_dependency(db_session):
    """Overrides DB dependency."""

    async def _override_db():
        yield db_session

    app.dependency_overrides[get_async_db] = _override_db
    yield
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def mock_jwt_auth():
    """Mocks the HTTP check to the auth service made by auth_middleware selectively."""
    from unittest.mock import MagicMock, patch

    import httpx

    from src.config.settings import settings

    original_get = httpx.AsyncClient.get

    mock_me_response = MagicMock()
    mock_me_response.status_code = 200
    mock_me_response.json.return_value = {
        "id": "00000000-0000-0000-0000-000000000101",
        "email": "manager@paisavasool.com",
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
async def seed_api_data(db_session: AsyncSession):
    """Seed data required for API test scenarios."""
    # 1. Seed Roles & Users mapping in auth schema safely
    from sqlalchemy import select

    # Check roles
    res_assoc = await db_session.execute(
        select(RoleMapping).where(RoleMapping.role_name == "FINANCE_ASSOCIATE")
    )
    role_assoc = res_assoc.scalar_one_or_none()
    if not role_assoc:
        role_assoc = RoleMapping(
            id=uuid4(),
            role_name="FINANCE_ASSOCIATE",
            description="Finance Associate",
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        db_session.add(role_assoc)
        await db_session.flush()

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

    # Clean up existing users with these emails to prevent conflicts
    for email in [MOCK_ASSOCIATE.email, MOCK_MANAGER.email]:
        res_user_by_email = await db_session.execute(
            select(UserMapping).where(UserMapping.email == email)
        )
        user_by_email = res_user_by_email.scalar_one_or_none()
        if user_by_email:
            await db_session.delete(user_by_email)
            await db_session.flush()

    # Clean up existing users with these IDs to prevent conflicts
    for uid in [MOCK_ASSOCIATE.sub, MOCK_MANAGER.sub]:
        res_user_by_id = await db_session.execute(
            select(UserMapping).where(UserMapping.id == uid)
        )
        user_by_id = res_user_by_id.scalar_one_or_none()
        if user_by_id:
            await db_session.delete(user_by_id)
            await db_session.flush()

    # Seed users (manager first to satisfy foreign key constraint users_manager_id_fkey)
    mgr_user = UserMapping(
        id=MOCK_MANAGER.sub,
        email=MOCK_MANAGER.email,
        first_name="Jane",
        last_name="Manager",
        password_hash="mock",
        role_id=role_mgr.id,
        is_active=True,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    db_session.add(mgr_user)
    await db_session.flush()

    assoc_user = UserMapping(
        id=MOCK_ASSOCIATE.sub,
        email=MOCK_ASSOCIATE.email,
        first_name="John",
        last_name="Associate",
        password_hash="mock",
        role_id=role_assoc.id,
        manager_id=MOCK_MANAGER.sub,
        is_active=True,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    db_session.add(assoc_user)
    await db_session.flush()

    # 2. Seed AR data
    cust = Customer(
        customer_code="CUST-API-99",
        customer_name="API TEST CLIENT",
    )
    db_session.add(cust)
    await db_session.flush()

    batch = InvoiceUploadBatch(
        file_name="invoice.zip",
        total_files=1,
        processed_files=1,
        success_count=1,
        failed_count=0,
        status="COMPLETED",
        uploaded_by=uuid4(),
    )
    db_session.add(batch)
    await db_session.flush()

    inv = Invoice(
        invoice_number="INV-API-99",
        customer_id=cust.id,
        invoice_date=date.today() - timedelta(days=20),
        due_date=date.today() - timedelta(days=5),
        currency="INR",
        subtotal_amount=1000.00,
        tax_amount=180.00,
        total_amount=1180.00,
        outstanding_amount=1180.00,
        status="PENDING",
        batch_id=batch.id,
    )
    db_session.add(inv)
    await db_session.flush()

    # Create collection case assigned to associate
    case = CollectionCase(
        invoice_id=inv.id,
        customer_id=cust.id,
        outstanding_amount_snapshot=1180.00,
        aging_bucket="0-30",
        priority="LOW",
        status="OPEN",
        assigned_to=assoc_user.id,
        manager_id=mgr_user.id,
    )
    db_session.add(case)
    await db_session.flush()

    return {
        "customer": cust,
        "invoice": inv,
        "case": case,
        "associate": assoc_user,
        "manager": mgr_user,
    }


@pytest.mark.asyncio
async def test_get_collections_endpoint_associate(seed_api_data):
    """Verify finance associate only receives their assigned cases."""

    async def mock_user_dependency():
        return MOCK_ASSOCIATE

    app.dependency_overrides[get_current_user] = mock_user_dependency

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/api/v1/collections", headers={"Authorization": "Bearer dummy_token"}
            )
            assert resp.status_code == 200
            data = resp.json()
            assert len(data) == 1
            assert data[0]["id"] == str(seed_api_data["case"].id)
            assert data[0]["assigned_to"] == str(MOCK_ASSOCIATE.sub)

    await _run()


@pytest.mark.asyncio
async def test_manual_promise_creation_endpoint(seed_api_data):
    """Verify manual payment promise endpoint and field validation rules."""

    async def mock_user_dependency():
        return MOCK_ASSOCIATE

    app.dependency_overrides[get_current_user] = mock_user_dependency

    promise_payload = {
        "promised_amount": 500.00,
        "promised_date": str(date.today() + timedelta(days=15)),
    }

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/v1/collections/{seed_api_data['case'].id}/promise",
                json=promise_payload,
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["promised_amount"] == 500.00
            assert data["status"] == "ACTIVE"

    await _run()


@pytest.mark.asyncio
async def test_associate_close_forbidden(seed_api_data):
    """Verify associates are forbidden from closing cases manually."""

    async def mock_user_dependency():
        return MOCK_ASSOCIATE

    app.dependency_overrides[get_current_user] = mock_user_dependency

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/v1/collections/{seed_api_data['case'].id}/close",
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 403  # Forbidden

    await _run()


@pytest.mark.asyncio
async def test_manager_close_success(seed_api_data):
    """Verify finance managers can manually close collection cases."""

    async def mock_user_dependency():
        return MOCK_MANAGER

    app.dependency_overrides[get_current_user] = mock_user_dependency

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/v1/collections/{seed_api_data['case'].id}/close",
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "CLOSED"
            assert data["closed_at"] is not None

    await _run()


@pytest.mark.asyncio
async def test_manager_override_status_success(seed_api_data):
    """Verify finance managers can override statuses."""

    async def mock_user_dependency():
        return MOCK_MANAGER

    app.dependency_overrides[get_current_user] = mock_user_dependency

    payload = {"new_status": "DISPUTED"}

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/v1/collections/{seed_api_data['case'].id}/override-status",
                json=payload,
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "DISPUTED"

    await _run()


@pytest.mark.asyncio
async def test_get_analytics_endpoints(seed_api_data):
    """Verify that analytics endpoints return appropriate data structures."""

    async def mock_user_dependency():
        return MOCK_MANAGER

    app.dependency_overrides[get_current_user] = mock_user_dependency

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp_aging = await client.get(
                "/api/v1/analytics/aging",
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp_aging.status_code == 200
            aging_data = resp_aging.json()
            assert "outstanding_amount" in aging_data

            resp_metrics = await client.get(
                "/api/v1/analytics/collections",
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp_metrics.status_code == 200
            metrics_data = resp_metrics.json()
            assert "open_cases" in metrics_data

    await _run()


@pytest.mark.asyncio
async def test_get_collection_by_id_endpoint(seed_api_data):
    """Verify fetching case by ID works with correct associate check."""

    # 1. Success case (Associate queries their own assigned case)
    async def mock_assoc_dependency():
        return MOCK_ASSOCIATE

    app.dependency_overrides[get_current_user] = mock_assoc_dependency

    async def _run_success():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                f"/api/v1/collections/{seed_api_data['case'].id}",
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 200
            assert resp.json()["id"] == str(seed_api_data["case"].id)

    await _run_success()

    # 2. Forbidden case (Associate queries a case assigned to another user)
    different_assoc = TokenPayload(
        sub=UUID("00000000-0000-0000-0000-000000000109"),
        email="assoc2@paisavasool.com",
        role=RoleName.FINANCE_ASSOCIATE,
        is_active=True,
    )

    async def mock_diff_dependency():
        return different_assoc

    app.dependency_overrides[get_current_user] = mock_diff_dependency

    async def _run_forbidden():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                f"/api/v1/collections/{seed_api_data['case'].id}",
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 403

    await _run_forbidden()


@pytest.mark.asyncio
async def test_get_open_collections_endpoint(seed_api_data):
    """Verify list of active/open collection cases."""

    async def mock_user_dependency():
        return MOCK_ASSOCIATE

    app.dependency_overrides[get_current_user] = mock_user_dependency

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/api/v1/collections/open",
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert len(data) >= 1

    await _run()


@pytest.mark.asyncio
async def test_create_collection_activity_endpoint(seed_api_data):
    """Verify that associate can log an activity."""

    async def mock_user_dependency():
        return MOCK_ASSOCIATE

    app.dependency_overrides[get_current_user] = mock_user_dependency

    payload = {
        "activity_type": "CALL_MADE",
        "notes": "Discussed payment terms with customer.",
    }

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/v1/collections/{seed_api_data['case'].id}/activity",
                json=payload,
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["activity_type"] == "CALL_MADE"
            assert data["notes"] == "Discussed payment terms with customer."

    await _run()


@pytest.mark.asyncio
async def test_reassign_collection_endpoint(seed_api_data):
    """Verify that manager can reassign case to another associate."""

    async def mock_user_dependency():
        return MOCK_MANAGER

    app.dependency_overrides[get_current_user] = mock_user_dependency

    new_assoc_id = UUID("00000000-0000-0000-0000-000000000102")
    payload = {"new_associate_id": str(new_assoc_id)}

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/v1/collections/{seed_api_data['case'].id}/reassign",
                json=payload,
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 200
            assert resp.json()["assigned_to"] == str(new_assoc_id)

    await _run()


@pytest.mark.asyncio
async def test_escalate_collection_endpoint(seed_api_data):
    """Verify that case can be escalated."""

    async def mock_user_dependency():
        return MOCK_ASSOCIATE

    app.dependency_overrides[get_current_user] = mock_user_dependency

    async def _run():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/v1/collections/{seed_api_data['case'].id}/escalate",
                headers={"Authorization": "Bearer dummy_token"},
            )
            assert resp.status_code == 200
            assert resp.json()["status"] == "ESCALATED"

    await _run()
