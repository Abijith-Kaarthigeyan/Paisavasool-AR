from src.core.services.normalization_service import NormalizationService
from src.data.models.postgres.customer import Customer
from src.data.repositories.customer_repository import CustomerRepository
from src.observability.logging.logger import logger


class CustomerResolutionService:
    def __init__(self, customer_repository: CustomerRepository):
        self.customer_repository = customer_repository

    async def resolve_customer(
        self,
        raw_customer_name: str,
        email: str | None = None,
        phone: str | None = None,
        billing_address: str | None = None,
    ) -> tuple[Customer, bool]:
        """Resolves an existing customer or creates a new one with aliases.

        Args:
            raw_customer_name: The raw customer name from invoice.
            email: Customer email address.
            phone: Customer phone number.
            billing_address: Customer billing address.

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

        async def update_blank_fields(cust: Customer):
            updated = False
            if email and not cust.email:
                cust.email = email
                updated = True
            if phone and not cust.phone:
                cust.phone = phone
                updated = True
            if billing_address and not cust.billing_address:
                cust.billing_address = billing_address
                updated = True
            if updated:
                await self.customer_repository.update_customer(cust)
                logger.info(
                    "Updated blank contact fields for customer: %s", cust.customer_name
                )

        async def prefer_more_specific_name(cust: Customer) -> None:
            existing = (cust.customer_name or "").strip()
            if len(normalized_name) > len(existing):
                cust.customer_name = normalized_name
                await self.customer_repository.update_customer(cust)
                logger.info(
                    "Updated customer name from %s to more specific %s",
                    existing,
                    normalized_name,
                )

        # 1. Search customer by normalized name
        customer = await self.customer_repository.get_by_name(normalized_name)
        if customer:
            logger.info(
                "Customer found by name: %s (ID: %s)", normalized_name, customer.id
            )
            await update_blank_fields(customer)
            return customer, False

        # 2. Search customer by alias
        customer = await self.customer_repository.get_by_alias(normalized_name)
        if customer:
            logger.info(
                "Customer found by alias: %s (ID: %s)", normalized_name, customer.id
            )
            await update_blank_fields(customer)
            return customer, False

        # 3. Compatible name match (e.g. GOOGLE ↔ GOOGLE INDIA)
        customer = await self.customer_repository.find_compatible_by_name(
            normalized_name
        )
        if customer:
            logger.info(
                "Customer found by compatible name: query=%s matched=%s (ID: %s)",
                normalized_name,
                customer.customer_name,
                customer.id,
            )
            await prefer_more_specific_name(customer)
            await update_blank_fields(customer)
            existing_alias = await self.customer_repository.get_by_alias(
                normalized_name
            )
            if not existing_alias:
                await self.customer_repository.create_customer_alias(
                    customer_id=customer.id, alias_name=normalized_name
                )
            return customer, False

        # 4. If not found, create customer and alias
        logger.info(
            "Customer not found. Creating new customer and alias for: %s",
            normalized_name,
        )
        customer = await self.customer_repository.create_customer(
            customer_name=normalized_name,
            email=email,
            phone=phone,
            billing_address=billing_address,
        )
        await self.customer_repository.create_customer_alias(
            customer_id=customer.id, alias_name=normalized_name
        )
        return customer, True
