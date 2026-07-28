import re


class NormalizationService:
    @staticmethod
    def normalize_invoice_number(invoice_number: str) -> str:
        """Standardizes invoice numbers into the format INV-XXXX.

        Args:
            invoice_number: The raw invoice number string.

        Returns:
            The normalized invoice number.
        """
        if not invoice_number:
            return ""
        clean = invoice_number.strip()
        # Regex to strip "INV" or "INVOICE", any spaces/slashes/symbols, and capture the actual code/digits.
        match = re.match(r"(?i)^(?:invoice|inv)[^a-zA-Z0-9]*(.*)$", clean)
        if match:
            suffix = match.group(1).strip()
            suffix_clean = re.sub(r"[^a-zA-Z0-9]", "", suffix)
            return f"INV-{suffix_clean.upper()}"
        else:
            # If no "INV" prefix but is numeric, prefix with "INV-"
            clean_num = re.sub(r"[^a-zA-Z0-9]", "", clean)
            if clean_num.isdigit():
                return f"INV-{clean_num}"
            return clean.upper()

    @staticmethod
    def normalize_payment_reference(reference: str | None) -> str:
        """Normalizes a payment UTR / reference by trimming and uppercasing.

        Args:
            reference: The raw payment reference string.

        Returns:
            The normalized reference, or empty string if missing/blank.
        """
        if not reference:
            return ""
        return reference.strip().upper()

    @staticmethod
    def normalize_customer_name(name: str) -> str:
        """Normalizes customer name by converting to uppercase, trimming, and stripping legal suffixes.

        Args:
            name: The raw customer name.

        Returns:
            The normalized customer name.
        """
        if not name:
            return ""
        # Convert to uppercase and strip
        name_upper = name.upper().strip()

        # Check if name is a generic placeholder representing unknown or not applicable
        if name_upper in {
            "UNKNOWN",
            "UNKNOWN CUSTOMER",
            "N/A",
            "NA",
            "NONE",
            "NOT AVAILABLE",
            "NULL",
        }:
            return ""

        # Suffixes to strip (matched as whole words)
        suffixes = ["PRIVATE", "LIMITED", "PVT", "LTD", "LLP", "CORPORATION", "INC"]
        pattern = r"\b(" + "|".join(suffixes) + r")\b"

        # Loop to handle cases with multiple suffixes (e.g. PVT LTD)
        while True:
            cleaned = re.sub(pattern, "", name_upper, flags=re.IGNORECASE).strip()
            cleaned = re.sub(r"\s+", " ", cleaned)
            if cleaned == name_upper:
                break
            name_upper = cleaned

        return name_upper

    @staticmethod
    def normalize_po_number(po_number: str | None) -> str | None:
        """Normalizes a purchase order number by trimming and uppercasing.

        Returns None when the value is missing or blank after normalization.
        """
        if not po_number:
            return None
        normalized = po_number.strip().upper()
        return normalized or None

    @staticmethod
    def normalize_grn_number(grn_number: str | None) -> str | None:
        """Normalizes a GRN number by trimming and uppercasing."""
        if not grn_number:
            return None
        normalized = grn_number.strip().upper()
        return normalized or None
