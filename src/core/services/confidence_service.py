from src.observability.logging.logger import logger


class ConfidenceService:
    """Service responsible for calculating matching confidence scores and determining workflow actions."""

    @staticmethod
    def evaluate_confidence(
        *,
        invoice_ids_exist: bool,
        invoice_score: float = 0.0,
        customer_score: float = 0.0,
    ) -> dict:
        """Evaluates confidence using scores and classifies matching actions.

        Args:
            invoice_ids_exist: True if invoice numbers were provided.
            invoice_score: RapidFuzz score for invoice number similarity.
            customer_score: RapidFuzz score for customer name similarity.

        Returns:
            A dictionary with:
                "confidence": float
                "decision_status": "AUTO_APPROVED" | "REVIEW_REQUIRED" | "REJECTED"
                "reason": str
        """
        if invoice_ids_exist:
            # Mode 1: Invoice Matching
            # Formula: confidence = invoice_score * 0.7 + customer_score * 0.3
            confidence = (invoice_score * 0.7) + (customer_score * 0.3)
            reason_template = (
                "Invoice ID match (Score: {inv_score:.1f}) and Customer match "
                "(Score: {cust_score:.1f}). Combined Confidence: {conf:.1f}%"
            )
        else:
            # Mode 2: Customer Matching (no invoice IDs)
            # Formula: confidence = customer_score
            confidence = customer_score
            reason_template = (
                "Customer match only (no invoice IDs, Score: {cust_score:.1f}). "
                "Confidence: {conf:.1f}%"
            )

        # Apply thresholds
        if confidence >= 95.0:
            status = "AUTO_APPROVED"
        elif confidence >= 80.0:
            status = "REVIEW_REQUIRED"
        else:
            status = "REJECTED"

        reason = reason_template.format(
            inv_score=invoice_score, cust_score=customer_score, conf=confidence
        )

        logger.info(
            "Confidence Evaluation: status=%s, confidence=%.2f, reason=%s",
            status,
            confidence,
            reason,
        )

        return {
            "confidence": confidence,
            "decision_status": status,
            "reason": reason,
        }
