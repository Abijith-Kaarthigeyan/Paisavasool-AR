from src.core.services.normalization_service import NormalizationService
from src.data.models.postgres.customer import Customer
from src.data.repositories.customer_repository import CustomerRepository
from src.observability.logging.logger import logger


class CustomerResolutionService:
    def __init__(self, customer_repository: CustomerRepository):
        self.customer_repository = customer_repository

    async def resolve_customer(self, raw_customer_name: str) -> tuple[Customer, bool]:
        """Resolves an existing customer or creates a new one with aliases.

        Args:
            raw_customer_name: The raw customer name from invoice.

        Returns:
            A tuple of (Customer, created) where created is True if a new customer was created.
        """
        normalized_name = NormalizationService.normalize_customer_name(
            raw_customer_name
        )
        if not normalized_name:
            logger.warning(
                "Empty customer name after normalization for: %s", raw_customer_name
            )
            normalized_name = "UNKNOWN CUSTOMER"

        # 1. Search customer by normalized name
        customer = await self.customer_repository.get_by_name(normalized_name)
        if customer:
            logger.info(
                "Customer found by name: %s (ID: %s)", normalized_name, customer.id
            )
            return customer, False

        # 2. Search customer by alias
        customer = await self.customer_repository.get_by_alias(normalized_name)
        if customer:
            logger.info(
                "Customer found by alias: %s (ID: %s)", normalized_name, customer.id
            )
            return customer, False

        # 3. If not found, create customer and alias
        logger.info(
            "Customer not found. Creating new customer and alias for: %s",
            normalized_name,
        )
        customer = await self.customer_repository.create_customer(
            customer_name=normalized_name
        )
        await self.customer_repository.create_customer_alias(
            customer_id=customer.id, alias_name=normalized_name
        )
        return customer, True
