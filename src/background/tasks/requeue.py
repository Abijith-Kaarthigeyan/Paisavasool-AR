import asyncio
import sys

from src.background.tasks.payment_matching_tasks import requeue_stuck_payment_uploads

if __name__ == "__main__":
    minutes = 30
    if len(sys.argv) > 1:
        try:
            minutes = int(sys.argv[1])
        except ValueError:
            print("Usage: python -m src.background.tasks.requeue [older_than_minutes]")
            sys.exit(1)

    print(
        f"Re-queueing payment uploads stuck in PROCESSING older than {minutes} minutes..."
    )
    count = asyncio.run(requeue_stuck_payment_uploads(older_than_minutes=minutes))
    print(f"Successfully re-queued {count} stuck payment uploads.")
