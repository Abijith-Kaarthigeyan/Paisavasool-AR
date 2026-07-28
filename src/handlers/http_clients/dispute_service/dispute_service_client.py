from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

import httpx
from jose import jwt

from src.config.settings import settings
from src.observability.logging.logger import logger
from src.schemas.email_intake import EmailIntakeDTO


class DisputeServiceClient:
    """HTTP Client for communicating with the Dispute Management microservice.

    Uses system JWT token to perform service-to-service authentication.
    """

    def __init__(self) -> None:
        """Initializes the dispute service client."""
        self.base_url = settings.DISPUTE_SERVICE_URL

    def _get_headers(self) -> dict[str, str]:
        """Generates the authorization headers using a system JWT token.

        Claims:
        {
            "sub": "ar-service",
            "role": "SYSTEM",
            "service": True
        }
        """
        payload = {
            "sub": "ar-service",
            "role": "SYSTEM",
            "service": True,
            "exp": datetime.now(UTC) + timedelta(hours=1),
            "iat": datetime.now(UTC),
        }
        token = jwt.encode(
            payload,
            settings.SECRET_KEY,
            algorithm=settings.ALGORITHM,
        )
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    async def create_case(self, dto: EmailIntakeDTO) -> dict[str, Any]:
        """Invokes the Dispute Service case intake API.

        POST /api/v1/cases/intake

        Args:
            dto: The email intake payload DTO.

        Returns:
            The parsed JSON response dict (containing case_id, case_number, status).

        Raises:
            httpx.HTTPStatusError: If the Dispute Service returns an error status code.
            Exception: If communication fails.
        """
        url = f"{self.base_url}/api/v1/cases/intake"
        headers = self._get_headers()
        payload = dto.model_dump(mode="json")

        logger.info(
            "Sending Case Intake request to Dispute Service: url=%s, message_id=%s",
            url,
            dto.message_id,
        )
        async with httpx.AsyncClient() as client:
            response = await client.post(
                url, json=payload, headers=headers, timeout=10.0
            )
            if response.status_code != 201 and response.status_code != 200:
                logger.error(
                    "Dispute Service Case Intake failed with status %d: %s",
                    response.status_code,
                    response.text,
                )
                response.raise_for_status()

            data = cast(dict[str, Any], response.json())
            logger.info(
                "Successfully created case in Dispute Service: case_id=%s, status=%s",
                data.get("case_id"),
                data.get("status"),
            )
            return data

    async def get_case(self, case_id: UUID) -> dict[str, Any]:
        """Retrieves details of a specific case by ID.

        GET /api/v1/cases/{id}

        Args:
            case_id: UUID of the case.

        Returns:
            The case details dictionary.

        Raises:
            httpx.HTTPStatusError: If retrieval fails.
        """
        url = f"{self.base_url}/api/v1/cases/{case_id}"
        headers = self._get_headers()

        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=headers, timeout=5.0)
            response.raise_for_status()
            return cast(dict[str, Any], response.json())

    async def health_check(self) -> bool:
        """Verifies Dispute Service availability.

        GET /health

        Returns:
            True if service is healthy, otherwise False.
        """
        url = f"{self.base_url}/health"
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(url, timeout=3.0)
                if response.status_code == 200:
                    data = cast(dict[str, Any], response.json())
                    return bool(data.get("status") == "ok")
                return False
        except Exception as e:
            logger.warning("Dispute Service health check failed: %s", str(e))
            return False
