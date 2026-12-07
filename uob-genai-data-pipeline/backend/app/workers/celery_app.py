from celery import Celery

from app.config import settings

celery_app = Celery(
    "genai_data_prep",
    broker=settings.broker_url,
    backend=settings.result_backend,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    timezone=settings.celery_timezone,
    enable_utc=False,
)
