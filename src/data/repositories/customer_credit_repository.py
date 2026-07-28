from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.customer_credit import CustomerCredit


class CustomerCreditRepository:
    """Repository class for managing database operations on the CustomerCredit entity."""

    def __init__(self, db: AsyncSession):
        """Initializes the repository with a database session.

        Args:
            db: The SQLAlchemy AsyncSession.
        """
        self.db = db

    async def create_credit(
        self,
        *,
        customer_id: UUID,
        payment_id: UUID,
        credit_amount: float,
        status: str = "AVAILABLE",
    ) -> CustomerCredit:
        """Creates a new customer credit record.

        Args:
            customer_id: The customer who gets the credit.
            payment_id: The overpaid payment ID.
            credit_amount: Excess amount.
            status: Status of the credit (AVAILABLE, USED).

        Returns:
            The created CustomerCredit entity.
        """
        credit = CustomerCredit(
            customer_id=customer_id,
            payment_id=payment_id,
            credit_amount=credit_amount,
            status=status,
        )
        self.db.add(credit)
        await self.db.flush()
        return credit

    async def get_credits_by_customer_id(
        self, customer_id: UUID
    ) -> list[CustomerCredit]:
        """Lists active credits for a customer.

        Args:
            customer_id: The UUID of the customer.

        Returns:
            A list of CustomerCredit records.
        """
        result = await self.db.execute(
            select(CustomerCredit).where(
                CustomerCredit.customer_id == customer_id,
                CustomerCredit.is_deleted.is_(False),
            )
        )
        return list(result.scalars().all())
