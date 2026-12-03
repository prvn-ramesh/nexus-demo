import pytest
from fastapi.testclient import TestClient

from core.config import Settings, get_settings
from presentation.api.app import create_app


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize("path", ["/health", "/v1/health"])
def test_health_endpoints_return_sanitized_targets(path: str) -> None:
    client = TestClient(create_app())

    response = client.get(path)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["environment"] == "local"

    services = body["services"]
    assert services["database"] == "postgresql+asyncpg://***@localhost:5432/mockbank"
    assert "mockbank:mockbank" not in services["database"]
    assert services["redis"] == "redis://localhost:6379/0"
    assert services["s3"] == {
        "endpoint_url": "http://localhost:9000",
        "bucket": "mock-bank-statements",
        "region": "us-east-1",
    }
    assert "access_key" not in services["s3"]
    assert "secret_key" not in services["s3"]
    assert services["smtp"] == {"host": "localhost", "port": 1025}
    assert services["mailpit_api_url"] == "http://localhost:8025"
    assert services["celery"] == {
        "broker_url": "redis://localhost:6379/1",
        "result_backend": "redis://localhost:6379/2",
    }


def test_settings_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:s3cr3t@db.internal:5432/bank")
    monkeypatch.setenv("REDIS_URL", "redis://:redispass@redis.internal:6379/3")
    monkeypatch.setenv("S3_ENDPOINT_URL", "https://s3.internal:9000")
    monkeypatch.setenv("S3_ACCESS_KEY", "custom-key")
    monkeypatch.setenv("S3_SECRET_KEY", "custom-secret")
    monkeypatch.setenv("S3_BUCKET", "custom-bucket")
    monkeypatch.setenv("SMTP_HOST", "mail.internal")
    monkeypatch.setenv("SMTP_PORT", "2525")
    monkeypatch.setenv("MAILPIT_API_URL", "https://mailpit.internal")

    overridden = Settings()
    assert overridden.app_env == "staging"
    assert overridden.database_url == "postgresql+asyncpg://user:s3cr3t@db.internal:5432/bank"
    assert overridden.redis_url == "redis://:redispass@redis.internal:6379/3"
    assert overridden.s3_endpoint_url == "https://s3.internal:9000"
    assert overridden.s3_bucket == "custom-bucket"
    assert overridden.smtp_host == "mail.internal"
    assert overridden.smtp_port == 2525
    assert overridden.mailpit_api_url == "https://mailpit.internal"

    get_settings.cache_clear()
    client = TestClient(create_app())
    body = client.get("/v1/health").json()
    assert body["environment"] == "staging"
    assert body["services"]["database"] == "postgresql+asyncpg://***@db.internal:5432/bank"
    assert body["services"]["redis"] == "redis://***@redis.internal:6379/3"
    assert "s3cr3t" not in str(body)
    assert "redispass" not in str(body)
    assert "custom-secret" not in str(body)
