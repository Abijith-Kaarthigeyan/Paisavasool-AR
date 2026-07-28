from fastapi import APIRouter, Depends

from src.api.rest.collections_dependencies import get_collection_analytics_service
from src.core.security.dependencies import require_roles
from src.core.services.collection_analytics_service import CollectionAnalyticsService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.collections import AgingSummaryResponse, CollectionsAnalyticsResponse

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/aging", response_model=AgingSummaryResponse)
async def get_analytics_aging(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    analytics_service: CollectionAnalyticsService = Depends(
        get_collection_analytics_service
    ),
):
    """Retrieve collections aging summary from open collection cases grouped by bucket."""
    return await analytics_service.get_aging_summary()


@router.get("/collections", response_model=CollectionsAnalyticsResponse)
async def get_analytics_collections(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    analytics_service: CollectionAnalyticsService = Depends(
        get_collection_analytics_service
    ),
):
    """Retrieve collections module KPIs and performance analytics."""
    return await analytics_service.get_collections_metrics()
