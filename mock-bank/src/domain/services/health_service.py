from urllib.parse import urlsplit, urlunsplit

from core.config import Settings


def _sanitize_url(raw_url: str) -> str:
    """Strip credentials from a URL before exposing it in health responses."""
    parts = urlsplit(raw_url)
    if not parts.username and not parts.password:
        return raw_url
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"***@{host}:{parts.port}" if parts.port else f"***@{host}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


class HealthService:
    """Reports application health and non-secret service targets."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def get_status(self) -> dict[str, object]:
        return {
            "status": "ok",
            "environment": self._settings.app_env,
            "services": {
                "database": _sanitize_url(self._settings.database_url),
                "redis": _sanitize_url(self._settings.redis_url),
                "s3": {
                    "endpoint_url": _sanitize_url(self._settings.s3_endpoint_url),
                    "bucket": self._settings.s3_bucket,
                    "region": self._settings.s3_region,
                },
                "smtp": {
                    "host": self._settings.smtp_host,
                    "port": self._settings.smtp_port,
                },
                "mailpit_api_url": _sanitize_url(self._settings.mailpit_api_url),
                "celery": {
                    "broker_url": _sanitize_url(self._settings.celery_broker_url),
                    "result_backend": _sanitize_url(self._settings.celery_result_backend),
                },
            },
        }
