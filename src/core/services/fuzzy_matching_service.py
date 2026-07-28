from rapidfuzz import fuzz

from src.core.services.normalization_service import NormalizationService
from src.observability.logging.logger import logger


class FuzzyMatchingService:
    """Service responsible for fuzzy matching customer names and invoice numbers using RapidFuzz."""

    @staticmethod
    def fuzzy_match_invoice(
        *,
        extracted_invoice_ids: list[str],
        extracted_customer_name: str | None,
        candidates: list[dict],
    ) -> dict:
        """Compares extracted invoice IDs and customer names against open invoice candidates.

        Args:
            extracted_invoice_ids: Extracted invoice code list.
            extracted_customer_name: Extracted customer name.
            candidates: List of candidate invoices from Candidate Search Service.

        Returns:
            A dictionary with:
                "candidate_invoice_id": str or None
                "invoice_score": float
                "customer_score": float
        """
        logger.info(
            "Fuzzy matching invoices against %d candidates. Extracted IDs: %s",
            len(candidates),
            extracted_invoice_ids,
        )

        if not candidates or not extracted_invoice_ids:
            return {
                "candidate_invoice_id": None,
                "invoice_score": 0.0,
                "customer_score": 0.0,
            }

        best_match = {
            "candidate_invoice_id": None,
            "invoice_score": 0.0,
            "customer_score": 0.0,
            "combined_score": 0.0,
        }

        # Normalize extracted customer name
        norm_ext_cust = (
            NormalizationService.normalize_customer_name(extracted_customer_name)
            if extracted_customer_name
            else ""
        )

        for candidate in candidates:
            cand_inv_num = candidate.get("invoice_number", "")
            norm_cand_inv = NormalizationService.normalize_invoice_number(cand_inv_num)

            cand_cust_name = candidate.get("customer_name", "")
            norm_cand_cust = NormalizationService.normalize_customer_name(
                cand_cust_name
            )

            # Compute customer score
            cust_score = 0.0
            if norm_ext_cust and norm_cand_cust:
                cust_score = float(fuzz.token_set_ratio(norm_ext_cust, norm_cand_cust))

            # Find best match score among all extracted invoice IDs for this candidate
            for ext_id in extracted_invoice_ids:
                norm_ext_inv = NormalizationService.normalize_invoice_number(ext_id)
                inv_score = float(fuzz.ratio(norm_ext_inv, norm_cand_inv))

                # Formula: confidence = invoice_score * 0.7 + customer_score * 0.3
                combined = inv_score * 0.7 + cust_score * 0.3

                if combined > best_match["combined_score"]:
                    best_match = {
                        "candidate_invoice_id": candidate["invoice_id"],
                        "invoice_score": inv_score,
                        "customer_score": cust_score,
                        "combined_score": combined,
                    }

        logger.info("Best fuzzy invoice match: %s", best_match)
        return {
            "candidate_invoice_id": best_match["candidate_invoice_id"],
            "invoice_score": best_match["invoice_score"],
            "customer_score": best_match["customer_score"],
        }

    @staticmethod
    def fuzzy_match_customer(
        *,
        extracted_customer_name: str,
        candidates: list[dict],
    ) -> dict:
        """Compares extracted customer name against candidate customers.

        Args:
            extracted_customer_name: Extracted customer name.
            candidates: List of customer candidates from Candidate Search Service.

        Returns:
            A dictionary with:
                "candidate_customer_id": str or None
                "customer_score": float
        """
        logger.info(
            "Fuzzy matching customer '%s' against %d candidates.",
            extracted_customer_name,
            len(candidates),
        )

        if not candidates or not extracted_customer_name:
            return {
                "candidate_customer_id": None,
                "customer_score": 0.0,
            }

        norm_ext_cust = NormalizationService.normalize_customer_name(
            extracted_customer_name
        )
        best_match = {
            "candidate_customer_id": None,
            "customer_score": 0.0,
        }

        for candidate in candidates:
            cand_name = candidate.get("customer_name", "")
            norm_cand_name = NormalizationService.normalize_customer_name(cand_name)

            # Check primary name
            score = float(fuzz.token_set_ratio(norm_ext_cust, norm_cand_name))

            # Check aliases
            aliases = candidate.get("aliases", [])
            for alias in aliases:
                norm_alias = NormalizationService.normalize_customer_name(alias)
                alias_score = float(fuzz.token_set_ratio(norm_ext_cust, norm_alias))
                if alias_score > score:
                    score = alias_score

            if score > best_match["customer_score"]:
                best_match = {
                    "candidate_customer_id": candidate["customer_id"],
                    "customer_score": score,
                }

        logger.info("Best fuzzy customer match: %s", best_match)
        return {
            "candidate_customer_id": best_match["candidate_customer_id"],
            "customer_score": best_match["customer_score"],
        }
