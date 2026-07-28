from datetime import date


class InvoiceStatusResolver:
    """Derives invoice status from outstanding amount, total, and due date."""

    EPSILON = 0.01
    OPEN_INVOICE_STATUSES = ("PENDING", "PARTIALLY_PAID", "OVERDUE", "DISPUTED")

    @classmethod
    def resolve_status(
        cls,
        *,
        outstanding_amount: float,
        total_amount: float,
        due_date: date,
        today: date,
    ) -> str:
        if outstanding_amount <= cls.EPSILON:
            return "PAID"
        if due_date < today:
            return "OVERDUE"
        if outstanding_amount >= total_amount - cls.EPSILON:
            return "PENDING"
        return "PARTIALLY_PAID"

    @classmethod
    def normalize_outstanding(cls, outstanding_amount: float) -> float:
        if outstanding_amount <= cls.EPSILON:
            return 0.0
        return round(outstanding_amount, 2)
