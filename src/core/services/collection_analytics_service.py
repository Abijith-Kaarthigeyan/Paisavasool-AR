from src.data.repositories.collection_case_repository import CollectionCaseRepository
from src.schemas.collections import AgingSummaryResponse, CollectionsAnalyticsResponse


class CollectionAnalyticsService:
    """Service for collections reporting and analytics."""

    def __init__(self, case_repository: CollectionCaseRepository):
        self.case_repository = case_repository

    @staticmethod
    def _build_aging_summary(summary: dict[str, float]) -> AgingSummaryResponse:
        total = sum(summary.values())
        return AgingSummaryResponse(
            outstanding_amount=total,
            current_amount=summary.get("CURRENT", 0.0),
            overdue_0_30=summary.get("0-30", 0.0),
            overdue_31_60=summary.get("31-60", 0.0),
            overdue_61_90=summary.get("61-90", 0.0),
            overdue_90_plus=summary.get("90_PLUS", 0.0),
        )

    async def get_aging_summary(self) -> AgingSummaryResponse:
        summary = await self.case_repository.get_aging_summary()
        return self._build_aging_summary(summary)

    async def get_collections_metrics(self) -> CollectionsAnalyticsResponse:
        metrics = await self.case_repository.get_analytics_metrics()
        return CollectionsAnalyticsResponse(
            open_cases=metrics["open_cases"],
            escalated_cases=metrics["escalated_cases"],
            broken_promises=metrics["broken_promises"],
            collected_amount=metrics["collected_amount"],
            collection_effectiveness=metrics["collection_effectiveness"],
        )
