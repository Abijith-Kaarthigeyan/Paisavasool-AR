from datetime import datetime
from uuid import uuid4

from src.data.models.postgres.customer import Customer
from src.data.models.postgres.payment import Payment
from src.data.models.postgres.payment_review_queue import PaymentReviewQueue
from src.schemas.payment_review import PaymentReviewResponse


def check_serialization() -> None:
    print(
        "Testing suggested customer properties on PaymentReviewQueue and serialization..."
    )

    # 1. Create a dummy customer
    customer_id = uuid4()
    mock_customer = Customer(
        id=customer_id,
        customer_code="CUST-MOCK-001",
        customer_name="Mock Customer Inc.",
    )

    # 2. Create a dummy payment linked to the customer
    payment_id = uuid4()
    mock_payment = Payment(
        id=payment_id,
        customer_id=customer_id,
        customer=mock_customer,
        customer_name_original="Original Extracted Name",
        payment_amount=12500.0,
        currency="INR",
    )

    # 3. Create a review queue item linked to the payment
    review_id = uuid4()
    mock_review_item = PaymentReviewQueue(
        id=review_id,
        payment_id=payment_id,
        payment=mock_payment,
        review_reason="Fuzzy match needed",
        confidence=88.5,
        status="PENDING",
        created_at=datetime.utcnow(),
    )

    # 4. Check the properties
    print(f"Queue Item ID: {mock_review_item.id}")
    print(f"Suggested Customer ID Property: {mock_review_item.suggested_customer_id}")
    print(
        f"Suggested Customer Name Property: {mock_review_item.suggested_customer_name}"
    )
    print(
        f"Suggested Customer Code Property: {mock_review_item.suggested_customer_code}"
    )

    assert mock_review_item.suggested_customer_id == customer_id
    assert mock_review_item.suggested_customer_name == "Mock Customer Inc."
    assert mock_review_item.suggested_customer_code == "CUST-MOCK-001"
    print("[OK] Model properties verified successfully!")
    # 5. Serialize using Pydantic schema
    response_data = PaymentReviewResponse.model_validate(mock_review_item)
    print("Serialized JSON response:")
    print(response_data.model_dump())

    assert response_data.suggested_customer_id == customer_id
    assert response_data.suggested_customer_name == "Mock Customer Inc."
    assert response_data.suggested_customer_code == "CUST-MOCK-001"
    print("[OK] Pydantic serialization verified successfully!")


if __name__ == "__main__":
    check_serialization()
