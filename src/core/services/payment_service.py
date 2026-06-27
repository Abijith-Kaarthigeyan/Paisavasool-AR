from uuid import UUID

from src.core.exceptions.business_exceptions import PaymentNotFoundException
from src.data.models.postgres.payment import Payment
from src.data.repositories.payment_repository import PaymentRepository


class PaymentService:
    """Service for payment read/query operations."""

    def __init__(self, payment_repository: PaymentRepository):
        self.payment_repository = payment_repository

    async def get_payment(self, payment_id: UUID) -> Payment:
        payment = await self.payment_repository.get_by_id(payment_id)
        if not payment:
            raise PaymentNotFoundException(f"Payment with ID {payment_id} not found.")
        return payment

    async def get_payment_by_reference(self, reference: str) -> Payment:
        payment = await self.payment_repository.get_by_reference(reference)
        if not payment:
            raise PaymentNotFoundException("Payment reference not found.")
        return payment
