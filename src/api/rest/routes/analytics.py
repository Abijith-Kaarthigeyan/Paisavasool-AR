from fastapi import APIRouter, Depends

from src.api.rest.collections_dependencies import get_collection_case_repository
from src.core.security.dependencies import require_roles
from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.collections import AgingSummaryResponse, CollectionsAnalyticsResponse

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/aging", response_model=AgingSummaryResponse)
async def get_analytics_aging(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
):
    """Retrieve collections aging summary from open collection cases grouped by bucket."""
    summary = await case_repo.get_aging_summary()
    total = sum(summary.values())
    return AgingSummaryResponse(
        outstanding_amount=total,
        CURRENT=summary.get("CURRENT", 0.0),
        **{"0-30": summary.get("0-30", 0.0)},
        **{"31-60": summary.get("31-60", 0.0)},
        **{"61-90": summary.get("61-90", 0.0)},
        **{"90_PLUS": summary.get("90_PLUS", 0.0)},
    )


@router.get("/collections", response_model=CollectionsAnalyticsResponse)
async def get_analytics_collections(
    current_user: TokenPayload = Depends(
        require_roles([RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE])
    ),
    case_repo: CollectionCaseRepository = Depends(get_collection_case_repository),
):
    """Retrieve collections module KPIs and performance analytics."""
    metrics = await case_repo.get_analytics_metrics()
    return CollectionsAnalyticsResponse(
        open_cases=metrics["open_cases"],
        escalated_cases=metrics["escalated_cases"],
        broken_promises=metrics["broken_promises"],
        collected_amount=metrics["collected_amount"],
        collection_effectiveness=metrics["collection_effectiveness"],
    )
