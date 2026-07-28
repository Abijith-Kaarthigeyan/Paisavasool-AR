from uuid import UUID

from src.data.models.postgres.matching_decision import MatchingDecision
from src.data.repositories.matching_decision_repository import (
    MatchingDecisionRepository,
)
from src.observability.logging.logger import logger


class AutoApprovalService:
    """Service responsible for handling automatic approvals of payments."""

    def __init__(self, matching_decision_repository: MatchingDecisionRepository):
        """Initializes the auto approval service.

        Args:
            matching_decision_repository: Repository for storing decisions.
        """
        self.matching_decision_repository = matching_decision_repository

    async def auto_approve(
        self,
        *,
        payment_id: UUID,
        case_type: str,
        confidence: float,
        reason: str,
    ) -> MatchingDecision:
        """Records an automatic approval decision for a payment.

        Args:
            payment_id: UUID of the payment.
            case_type: The classified workflow case.
            confidence: The matching confidence score.
            reason: Explanation of structural match.

        Returns:
            The created MatchingDecision database entity.
        """
        logger.info(
            "Auto-approving payment %s with confidence %.2f. Reason: %s",
            payment_id,
            confidence,
            reason,
        )
        return await self.matching_decision_repository.create_decision(
            payment_id=payment_id,
            decision_type=case_type,
            confidence=confidence,
            decision_reason=reason,
            decision_status="AUTO_APPROVED",
        )
