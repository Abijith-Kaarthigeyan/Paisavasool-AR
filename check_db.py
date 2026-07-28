import asyncio
from uuid import UUID

from src.data.clients.postgres_client import AsyncSessionLocal
from src.data.repositories.batch_repository import BatchRepository


async def main() -> None:
    async with AsyncSessionLocal() as session:
        repo = BatchRepository(session)
        batch_id = UUID("8776e5da-5a87-42dc-8328-e5b4e3b7b099")
        invoices = await repo.get_batch_invoices(batch_id)
        print(f"Invoices retrieved by repo method: {len(invoices)}")
        for inv in invoices:
            print(
                f"ID: {inv.id} | Number: {inv.invoice_number} | Customer: {inv.customer}"
            )


if __name__ == "__main__":
    asyncio.run(main())
