from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.data.models.postgres.payment_match import PaymentMatch


class PaymentMatchRepository:
    """Repository class for managing database operations on the PaymentMatch entity."""

    def __init__(self, db: AsyncSession):
        """Initializes the repository with a database session.

        Args:
            db: The SQLAlchemy AsyncSession.
        """
        self.db = db

    async def create_match(
        self,
        *,
        payment_id: UUID,
        invoice_id: UUID,
        matched_amount: float,
        confidence_score: float,
        match_type: str,
    ) -> PaymentMatch:
        """Creates a new payment-to-invoice match mapping record.

        Args:
            payment_id: UUID of the payment.
            invoice_id: UUID of the invoice.
            matched_amount: Amount allocated.
            confidence_score: Matching confidence.
            match_type: Matching technique category (EXACT, FUZZY, MANUAL).

        Returns:
            The created PaymentMatch entity.
        """
        match = PaymentMatch(
            payment_id=payment_id,
            invoice_id=invoice_id,
            matched_amount=matched_amount,
            confidence_score=confidence_score,
            match_type=match_type,
        )
        self.db.add(match)
        await self.db.flush()
        return match

    async def get_matches_by_payment_id(self, payment_id: UUID) -> list[PaymentMatch]:
        """Retrieves all match records for a given payment.

        Args:
            payment_id: The UUID of the payment.

        Returns:
            A list of PaymentMatch entities.
        """
        result = await self.db.execute(
            select(PaymentMatch)
            .options(selectinload(PaymentMatch.invoice))
            .where(
                PaymentMatch.payment_id == payment_id,
                PaymentMatch.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def get_matches_by_invoice_id(self, invoice_id: UUID) -> list[PaymentMatch]:
        """Retrieves all match records for a given invoice."""
        result = await self.db.execute(
            select(PaymentMatch).where(
                PaymentMatch.invoice_id == invoice_id,
                PaymentMatch.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())

    async def get_total_paid_for_invoice(self, invoice_id: UUID) -> float:
        matches = await self.get_matches_by_invoice_id(invoice_id)
        return sum(float(m.matched_amount) for m in matches)
