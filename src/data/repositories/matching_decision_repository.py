from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.matching_decision import MatchingDecision


class MatchingDecisionRepository:
    """Repository class for managing database operations on the MatchingDecision entity."""

    def __init__(self, db: AsyncSession):
        """Initializes the repository with a database session.

        Args:
            db: The SQLAlchemy AsyncSession.
        """
        self.db = db

    async def create_decision(
        self,
        *,
        payment_id: UUID,
        decision_type: str,
        confidence: float,
        decision_reason: str,
        decision_status: str,
        created_by: UUID | None = None,
    ) -> MatchingDecision:
        """Creates a new matching decision entry in the database.

        Args:
            payment_id: The UUID of the payment.
            decision_type: Classification (e.g. SINGLE_INVOICE).
            confidence: Score representing matching reliability.
            decision_reason: Explanation of structural match findings.
            decision_status: Decision resolution state (AUTO_APPROVED, MANUALLY_APPROVED, REJECTED).
            created_by: The user ID or agent ID.

        Returns:
            The created MatchingDecision entity.
        """
        decision = MatchingDecision(
            payment_id=payment_id,
            decision_type=decision_type,
            confidence=confidence,
            decision_reason=decision_reason,
            decision_status=decision_status,
            created_by=created_by,
        )
        self.db.add(decision)
        await self.db.flush()
        return decision
