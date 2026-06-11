from datetime import date
from uuid import UUID

from src.data.models.postgres.payment import Payment
from src.data.repositories.payment_repository import PaymentRepository
from src.observability.logging.logger import logger


class PaymentCreationService:
    """Service responsible for creating Payment records from extracted PDF details."""

    def __init__(self, payment_repository: PaymentRepository):
        """Initializes the service with payment repository.

        Args:
            payment_repository: The PaymentRepository.
        """
        self.payment_repository = payment_repository

    async def create_payment_record(
        self,
        *,
        payment_upload_id: UUID,
        customer_name_original: str,
        payment_amount: float,
        payment_date: date,
        currency: str = "INR",
        payment_reference: str | None = None,
        customer_id: UUID | None = None,
        status: str = "PROCESSING",
    ) -> Payment:
        """Persists a new Payment record in the database.

        Args:
            payment_upload_id: UUID of the upload.
            customer_name_original: Name of customer.
            payment_amount: Amount of payment.
            payment_date: Date payment occurred.
            currency: Currency code.
            payment_reference: Transaction reference.
            customer_id: Resolved customer ID (if any).
            status: Status of payment.

        Returns:
            The created Payment database model.
        """
        logger.info(
            "Creating payment record for upload %s, amount %s, customer_original %s",
            payment_upload_id,
            payment_amount,
            customer_name_original,
        )
        return await self.payment_repository.create_payment(
            payment_upload_id=payment_upload_id,
            customer_name_original=customer_name_original,
            payment_amount=payment_amount,
            payment_date=payment_date,
            currency=currency,
            payment_reference=payment_reference,
            customer_id=customer_id,
            status=status,
        )
