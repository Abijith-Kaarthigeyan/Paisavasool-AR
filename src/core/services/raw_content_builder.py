class RawContentBuilder:
    """Builder service to normalize incoming email content (subject, body, attachments) into a unified string.

    Format:
    SUBJECT:
    {subject}

    EMAIL BODY:
    {body}

    ATTACHMENT CONTENT:
    {attachment_text}
    """

    @staticmethod
    def build(
        *, subject: str | None, body: str | None, attachment_text: str | None
    ) -> str:
        """Builds a normalized text representation from subject, body, and attachment contents.

        Args:
            subject: Subject line.
            body: Email body.
            attachment_text: Extracted text from all attachments.

        Returns:
            Normalized string.
        """
        parts = []

        parts.append(f"SUBJECT:\n{subject or ''}")
        parts.append(f"EMAIL BODY:\n{body or ''}")
        parts.append(f"ATTACHMENT CONTENT:\n{attachment_text or ''}")

        return "\n\n".join(parts)
