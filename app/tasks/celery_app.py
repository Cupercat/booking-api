from celery import Celery

from app.config import settings

celery_app = Celery("booking", broker=settings.redis_url, backend=settings.redis_url,
                    include=["app.tasks.tasks"])
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "booking-reminders": {"task": "app.tasks.send_reminders", "schedule": 60.0},
    },
)
