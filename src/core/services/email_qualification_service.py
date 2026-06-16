from src.observability.logging.logger import logger

PAYMENT_SUBJECT_KEYWORDS = [
    "payment",
    "payments",
    "payment advice",
    "remittance",
    "remittance advice",
    "payment confirmation",
    "settlement",
    "utr",
    "transaction",
    "invoice",
]

PAYMENT_BODY_INDICATORS = [
    "inr",
    "₹",
    "utr",
    "transaction reference",
    "payment",
    "payments",
    "inv",
    "fund",
    "invoice",
    "invoices",
    "settlement",
    "remittance",
    "amount",
    "payment reference",
    "invoice number",
    "invoice reference",
]


class EmailQualificationService:
    """Service to deterministically qualify whether an email is payment-related

    without using any LLMs or non-deterministic classifiers.
    """

    @staticmethod
    def qualify_email(
        subject: str, body: str, has_pdf: bool
    ) -> tuple[bool, str | None]:
        """Qualifies an email based on the subject, body, and attachment status.

        Args:
            subject: The subject of the email.
            body: The text body of the email.
            has_pdf: Boolean indicating whether a PDF attachment is present.

        Returns:
            A tuple of (is_qualified, rejection_reason).
        """
        # 1. Email contains a PDF attachment
        if has_pdf:
            logger.info("Email qualified: contains a PDF attachment.")
            return True, None

        # Lowercase subject and body for case-insensitive matching
        subj_lower = subject.lower() if subject else ""
        body_lower = body.lower() if body else ""

        # 2. Subject contains one or more payment-related keywords
        for keyword in PAYMENT_SUBJECT_KEYWORDS:
            if keyword in subj_lower:
                logger.info("Email qualified: subject contains keyword '%s'.", keyword)
                return True, None

        # 3. Body contains one or more payment-related indicators
        for indicator in PAYMENT_BODY_INDICATORS:
            if indicator in body_lower:
                logger.info("Email qualified: body contains indicator '%s'.", indicator)
                return True, None

        logger.info("Email rejected: does not match any qualification criteria.")
        return False, "NOT_PAYMENT_RELATED"
