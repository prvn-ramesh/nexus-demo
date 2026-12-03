from celery import Celery
from core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "mock_bank",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["infrastructure.celery.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "poll_mailpit_to_stream": {
            "task": "mock_bank.poll_mailpit_to_stream",
            "schedule": 30.0,
        },
        "afasa_sla_watchdog": {
            "task": "mock_bank.afasa_sla_watchdog",
            "schedule": 60.0,
        },
        "consume_audit_stream": {
            "task": "mock_bank.consume_audit_stream",
            "schedule": 15.0,
        },
    },
)
