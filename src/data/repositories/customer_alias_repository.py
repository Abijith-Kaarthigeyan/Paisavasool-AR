from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.data.models.postgres.customer import Customer
from src.data.models.postgres.customer_alias import CustomerAlias


class CustomerAliasRepository:
    """Repository class for managing database operations on CustomerAlias records."""

    def __init__(self, db: AsyncSession):
        """Initializes the repository with a database session.

        Args:
            db: The SQLAlchemy AsyncSession.
        """
        self.db = db

    async def get_by_alias(self, alias_name: str) -> Customer | None:
        """Finds the Customer associated with the given alias name.

        Args:
            alias_name: The name of the alias to search.

        Returns:
            The associated Customer object or None.
        """
        alias_clean = alias_name.strip().upper()
        result = await self.db.execute(
            select(Customer)
            .join(CustomerAlias)
            .where(
                func.upper(CustomerAlias.alias_name) == alias_clean,
                Customer.is_deleted.is_(False),
            )
        )
        return result.scalars().first()

    async def create_alias(self, customer_id: UUID, alias_name: str) -> CustomerAlias:
        """Creates a new customer alias record.

        Args:
            customer_id: The Customer UUID.
            alias_name: The alias string.

        Returns:
            The created CustomerAlias entity.
        """
        alias = CustomerAlias(
            customer_id=customer_id,
            alias_name=alias_name.strip().upper(),
        )
        self.db.add(alias)
        await self.db.flush()
        return alias
