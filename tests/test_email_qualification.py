from src.core.services.email_qualification_service import EmailQualificationService


def test_qualify_with_pdf_attachment():
    """Verifies that an email with a PDF attachment is qualified immediately."""
    qualified, reason = EmailQualificationService.qualify_email(
        subject="Hello", body="Test message", has_pdf=True
    )
    assert qualified is True
    assert reason is None


def test_qualify_with_subject_keywords():
    """Verifies that matching subject keywords qualify the email (case-insensitive)."""
    # Test lowercase
    qualified, reason = EmailQualificationService.qualify_email(
        subject="remittance advice for June", body="Hello team", has_pdf=False
    )
    assert qualified is True
    assert reason is None

    # Test uppercase
    qualified, reason = EmailQualificationService.qualify_email(
        subject="SETTLEMENT CONFIRMED", body="", has_pdf=False
    )
    assert qualified is True
    assert reason is None

    # Test mixed case
    qualified, reason = EmailQualificationService.qualify_email(
        subject="New InVoIcE is ready", body="", has_pdf=False
    )
    assert qualified is True
    assert reason is None


def test_qualify_with_body_indicators():
    """Verifies that matching body indicators qualify the email (case-insensitive)."""
    # Test INR indicator
    qualified, reason = EmailQualificationService.qualify_email(
        subject="Update", body="We have sent INR 100000", has_pdf=False
    )
    assert qualified is True
    assert reason is None

    # Test currency symbol
    qualified, reason = EmailQualificationService.qualify_email(
        subject="Update", body="Please find ₹500 in your account", has_pdf=False
    )
    assert qualified is True
    assert reason is None

    # Test UTR indicator
    qualified, reason = EmailQualificationService.qualify_email(
        subject="Advice", body="UTR number is SBIN123456", has_pdf=False
    )
    assert qualified is True
    assert reason is None


def test_reject_non_payment_related():
    """Verifies that non-payment emails are rejected with the correct reason."""
    qualified, reason = EmailQualificationService.qualify_email(
        subject="Meeting request",
        body="Hi, are you available at 3 PM today?",
        has_pdf=False,
    )
    assert qualified is False
    assert reason == "NOT_PAYMENT_RELATED"


def test_reject_empty_email():
    """Verifies that completely empty emails are rejected."""
    qualified, reason = EmailQualificationService.qualify_email(
        subject="", body="", has_pdf=False
    )
    assert qualified is False
    assert reason == "NOT_PAYMENT_RELATED"
