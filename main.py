import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError

from src.api.middleware.auth import auth_middleware
from src.api.middleware.cors import setup_cors
from src.api.middleware.logging import logging_middleware
from src.api.middleware.request_id import request_id_middleware
from src.api.rest.routes.analytics import router as analytics_router
from src.api.rest.routes.collections import (
    router as collections_router,
)
from src.api.rest.routes.collections import (
    router_promises,
    router_reminders,
)
from src.api.rest.routes.customers import router as customers_router
from src.api.rest.routes.document_upload import router as document_upload_router
from src.api.rest.routes.email_intake_routes import router as email_intake_router
from src.api.rest.routes.invoices import router as invoice_router
from src.api.rest.routes.payment_review import router as payment_review_router
from src.api.rest.routes.payment_upload import router as payment_upload_router
from src.api.rest.routes.review import router as review_router
from src.api.rest.routes.upload import router as upload_router
from src.config.settings import settings
from src.core.exceptions.base import AppException
from src.core.exceptions.handlers import (
    app_exception_handler,
    global_exception_handler,
    validation_exception_handler,
)
from src.observability.logging.logger import logger


async def email_polling_loop() -> None:
    """Asynchronous background worker task that polls Gmail for new payments."""
    logger.info("Initializing background email polling task...")
    # Give the application a few seconds to fully start up and stabilize
    await asyncio.sleep(5)

    while True:
        try:
            from src.core.services.audit_service import AuditService
            from src.core.services.email_classification_agent import (
                EmailIntakeClassificationAgent,
            )
            from src.core.services.email_intake_service import EmailIntakeService
            from src.core.services.payment_matching_trigger_service import (
                PaymentMatchingTriggerService,
            )
            from src.core.services.payment_upload_service import PaymentUploadService
            from src.core.services.routing_service import RoutingService
            from src.data.clients.postgres_client import AsyncSessionLocal
            from src.data.repositories.audit_repository import AuditRepository
            from src.data.repositories.payment_upload_repository import (
                PaymentUploadRepository,
            )
            from src.handlers.http_clients.dispute_service.dispute_service_client import (
                DisputeServiceClient,
            )

            async with AsyncSessionLocal() as db:
                repo = PaymentUploadRepository(db)
                audit_service = AuditService(AuditRepository(db))
                trigger_service = PaymentMatchingTriggerService()
                upload_service = PaymentUploadService(
                    payment_upload_repository=repo,
                    matching_trigger_service=trigger_service,
                    audit_service=audit_service,
                )
                agent = EmailIntakeClassificationAgent()
                client = DisputeServiceClient()
                routing = RoutingService(
                    payment_upload_service=upload_service,
                    dispute_service_client=client,
                    audit_service=audit_service,
                )
                reader = EmailIntakeService(
                    classification_agent=agent,
                    routing_service=routing,
                )

            await reader.process_unread_emails()
        except Exception as e:
            logger.error(
                "Exception in background email polling loop: %s",
                str(e),
                exc_info=True,
            )

        await asyncio.sleep(settings.EMAIL_POLLING_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup operations (e.g. database connections check or queue initialization)
    polling_task = None
    if settings.EMAIL_POLLING_ENABLED:
        polling_task = asyncio.create_task(email_polling_loop())
    yield
    # Shutdown operations
    if polling_task:
        polling_task.cancel()
        with suppress(asyncio.CancelledError):
            await polling_task


app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    description="Accounts Receivable (AR) & Invoice Ingestion Service for Paisa Vasool Accounts Receivable Assistant.",
    lifespan=lifespan,
)

setup_cors(app)

# Register custom exception handlers
app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)

# Include API routes
app.include_router(upload_router, prefix="/api/v1")
app.include_router(document_upload_router, prefix="/api/v1")
app.include_router(email_intake_router, prefix="/api/v1")
app.include_router(invoice_router, prefix="/api/v1")
app.include_router(review_router, prefix="/api/v1")
app.include_router(payment_upload_router, prefix="/api/v1")
app.include_router(payment_review_router, prefix="/api/v1")
app.include_router(customers_router, prefix="/api/v1")
app.include_router(collections_router, prefix="/api/v1")
app.include_router(router_promises, prefix="/api/v1")
app.include_router(router_reminders, prefix="/api/v1")
app.include_router(analytics_router, prefix="/api/v1")


@app.get("/")
async def root():
    return {"message": "Paisa Vasool AR Service"}


@app.get("/health")
async def health():
    from fastapi import Response

    from src.observability.health_check import check_postgres, check_redis

    postgres_ok = await check_postgres()
    redis_ok = check_redis()

    status = "ok" if (postgres_ok and redis_ok) else "degraded"
    content = {
        "status": status,
        "service": "ar-service",
        "postgres": "connected" if postgres_ok else "disconnected",
        "redis": "connected" if redis_ok else "disconnected",
    }

    status_code = 200 if status == "ok" else 503
    return Response(
        content=import_json_dumps(content),
        media_type="application/json",
        status_code=status_code,
    )


def import_json_dumps(data):
    import json

    return json.dumps(data)


# Register Middlewares (note: middleware execution order is bottom-to-top)
@app.middleware("http")
async def app_logging_middleware(request: Request, call_next):
    return await logging_middleware(request, call_next)


@app.middleware("http")
async def app_request_id_middleware(request: Request, call_next):
    return await request_id_middleware(request, call_next)


@app.middleware("http")
async def app_auth_middleware(request: Request, call_next):
    return await auth_middleware(request, call_next)
