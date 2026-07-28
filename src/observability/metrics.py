import threading
from typing import Any

from redis import Redis

from src.config.settings import settings
from src.observability.logging.logger import logger


class MetricsManager:
    """Distributed metrics tracker utilizing Redis as backend.

    Falls back to process-local thread-safe dictionary counters if Redis is not configured or offline.
    """

    _instance = None
    _lock = threading.Lock()

    def __new__(cls, *args: Any, **kwargs: Any) -> "MetricsManager":
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._init_manager()
            return cls._instance

    def _init_manager(self) -> None:
        self.redis_client = None
        self._local_metrics: dict[str, int] = {
            "emails_processed_total": 0,
            "payment_emails_total": 0,
            "dispute_emails_total": 0,
            "other_emails_total": 0,
            "classification_failures_total": 0,
            "low_confidence_classifications_total": 0,
            "manual_review_queue_total": 0,
        }
        redis_url = settings.REDIS_URL
        if redis_url:
            try:
                self.redis_client = Redis.from_url(redis_url, decode_responses=True)
                # Test connection
                self.redis_client.ping()
                logger.info(
                    "MetricsManager successfully connected to Redis: %s", redis_url
                )
            except Exception as e:
                logger.warning(
                    "MetricsManager failed to connect to Redis, using in-memory fallback. Error: %s",
                    str(e),
                )
                self.redis_client = None

    def increment(self, metric_name: str, amount: int = 1) -> None:
        """Increments a counter metric.

        Args:
            metric_name: Name of the metric.
            amount: Value to increment by.
        """
        redis_key = f"ar:metrics:{metric_name}"
        if self.redis_client:
            try:
                self.redis_client.incrby(redis_key, amount)
                return
            except Exception as e:
                logger.error(
                    "Failed to write metric %s to Redis: %s", metric_name, str(e)
                )

        # Fallback to local memory
        with self._lock:
            if metric_name in self._local_metrics:
                self._local_metrics[metric_name] += amount
            else:
                self._local_metrics[metric_name] = amount

    def get_value(self, metric_name: str) -> int:
        """Retrieves the current value of a metric.

        Args:
            metric_name: Name of the metric.

        Returns:
            The current counter value.
        """
        redis_key = f"ar:metrics:{metric_name}"
        if self.redis_client:
            try:
                val = self.redis_client.get(redis_key)
                return int(val) if val else 0
            except Exception as e:
                logger.error(
                    "Failed to read metric %s from Redis: %s", metric_name, str(e)
                )

        # Fallback to local memory
        with self._lock:
            return self._local_metrics.get(metric_name, 0)

    def get_all_metrics(self) -> dict[str, int]:
        """Returns all metrics as a dictionary.

        Returns:
            A dictionary containing all metric names and their current values.
        """
        metric_names = [
            "emails_processed_total",
            "payment_emails_total",
            "dispute_emails_total",
            "other_emails_total",
            "classification_failures_total",
            "low_confidence_classifications_total",
            "manual_review_queue_total",
        ]
        return {name: self.get_value(name) for name in metric_names}


metrics_manager = MetricsManager()
