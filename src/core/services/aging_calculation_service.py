from datetime import date

from src.core.exceptions.business_exceptions import AgingCalculationException


class AgingCalculationService:
    """Service to handle aging bucket assignment and collections priority calculation."""

    @staticmethod
    def calculate_bucket(due_date: date, today: date) -> str:
        """Calculate the aging bucket based on due date and target date.

        Args:
            due_date: The invoice due date.
            today: The date to calculate aging relative to.

        Returns:
            The aging bucket name.
        """
        try:
            if due_date > today:
                return "CURRENT"
            days_overdue = (today - due_date).days
            if days_overdue <= 30:
                return "0-30"
            elif days_overdue <= 60:
                return "31-60"
            elif days_overdue <= 90:
                return "61-90"
            else:
                return "90_PLUS"
        except Exception as e:
            raise AgingCalculationException(
                f"Error calculating aging bucket: {e}"
            ) from e

    @staticmethod
    def calculate_priority(bucket: str) -> str:
        """Determine collection priority based on the aging bucket.

        Args:
            bucket: The aging bucket name.

        Returns:
            Priority level (LOW, MEDIUM, HIGH).
        """
        if bucket in ("90_PLUS", "61-90"):
            return "HIGH"
        elif bucket == "31-60":
            return "MEDIUM"
        elif bucket == "0-30":
            return "LOW"
        return "LOW"
