from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.payment import Payment


class PaymentRepository:
    """Repository class for managing database operations on the Payment entity."""

    def __init__(self, db: AsyncSession):
        """Initializes the repository with a database session.

        Args:
            db: The SQLAlchemy AsyncSession.
        """
        self.db = db

    async def get_by_id(self, payment_id: UUID) -> Payment | None:
        """Retrieves a payment record by its ID.

        Args:
            payment_id: The UUID of the payment.

        Returns:
            The Payment object or None if not found or deleted.
        """
        result = await self.db.execute(
            select(Payment).where(
                Payment.id == payment_id, Payment.is_deleted.is_(False)
            )
        )
        return result.scalar_one_or_none()

    async def get_by_upload_id(self, payment_upload_id: UUID) -> Payment | None:
        """Retrieves the payment record linked to a payment upload.

        Args:
            payment_upload_id: The UUID of the payment upload.

        Returns:
            The Payment object or None if not found or deleted.
        """
        result = await self.db.execute(
            select(Payment)
            .where(
                Payment.payment_upload_id == payment_upload_id,
                Payment.is_deleted.is_(False),
            )
            .order_by(Payment.created_at.desc())
        )
        return result.scalars().first()

    async def create_payment(
        self,
        *,
        payment_upload_id: UUID,
        customer_name_original: str,
        payment_amount: float,
        payment_date: str,
        currency: str = "INR",
        payment_reference: str | None = None,
        customer_id: UUID | None = None,
        status: str = "PROCESSING",
    ) -> Payment:
        """Creates a new payment record.

        Args:
            payment_upload_id: UUID of the related upload.
            customer_name_original: Original customer name.
            payment_amount: Paid amount.
            payment_date: Date of payment.
            currency: Currency code.
            payment_reference: Unique payment reference string.
            customer_id: Resolved customer UUID if matches.
            status: Initial payment status.

        Returns:
            The created Payment entity.
        """
        payment = Payment(
            payment_upload_id=payment_upload_id,
            customer_id=customer_id,
            customer_name_original=customer_name_original,
            payment_reference=payment_reference,
            payment_amount=payment_amount,
            payment_date=payment_date,
            currency=currency,
            status=status,
        )
        self.db.add(payment)
        await self.db.flush()
        return payment

    async def update_payment(self, payment: Payment) -> Payment:
        """Saves modifications made to the Payment object.

        Args:
            payment: The modified Payment object.

        Returns:
            The updated Payment entity.
        """
        await self.db.flush()
        return payment

    async def get_by_reference(self, reference: str) -> Payment | None:
        """Retrieves the most recent payment matching a reference number."""
        result = await self.db.execute(
            select(Payment)
            .where(
                Payment.payment_reference == reference,
                Payment.is_deleted.is_(False),
            )
            .order_by(Payment.created_at.desc())
        )
        return result.scalars().first()

    async def find_active_by_reference(self, reference: str) -> Payment | None:
        """Finds a non-REJECTED payment with the same normalized UTR/reference.

        Used for duplicate detection. Case and leading/trailing whitespace are
        ignored. Soft-deleted and REJECTED payments are excluded so a previously
        rejected upload can be re-ingested.

        Args:
            reference: Already-normalized payment reference (trim + uppercase).

        Returns:
            The most recent matching active Payment, or None.
        """
        if not reference:
            return None
        result = await self.db.execute(
            select(Payment)
            .where(
                func.upper(func.trim(Payment.payment_reference)) == reference,
                Payment.is_deleted.is_(False),
                Payment.status != "REJECTED",
            )
            .order_by(Payment.created_at.desc())
        )
        return result.scalars().first()

    async def get_payments_by_customer_id(self, customer_id: UUID) -> list[Payment]:
        """Lists all payments associated with a specific customer.

        Args:
            customer_id: The UUID of the customer.

        Returns:
            A list of Payment entities.
        """
        result = await self.db.execute(
            select(Payment).where(
                Payment.customer_id == customer_id, Payment.is_deleted.is_(False)
            )
        )
        return list(result.scalars().all())
