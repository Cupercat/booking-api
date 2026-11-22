import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models import Booking, Notification
from app.tasks.celery_app import celery_app

log = logging.getLogger(__name__)

engine = create_engine(settings.sync_database_url, pool_pre_ping=True)
SyncSession = sessionmaker(engine, expire_on_commit=False)


def _fmt(b: Booking) -> str:
    return f"«{b.room.name}», {b.start_time:%d.%m.%Y %H:%M} – {b.end_time:%H:%M} UTC"


@celery_app.task(name="app.tasks.notify_booking", bind=True,
                 autoretry_for=(Exception,), retry_backoff=True, max_retries=5)
def notify_booking(self, booking_id: int, event: str) -> None:
    """Уведомление о создании/отмене брони (запись в таблицу notifications)."""
    with SyncSession() as session:
        b = session.get(Booking, booking_id)
        if b is None:
            return
        text = {
            "created": f"Бронь #{b.id} создана: {_fmt(b)}. Сумма: {b.total_price}",
            "cancelled": f"Бронь #{b.id} отменена: {_fmt(b)}",
        }[event]
        session.add(Notification(user_id=b.user_id, booking_id=b.id, type=event, message=text))
        session.commit()
        log.info("Notification %s for booking %s", event, booking_id)


@celery_app.task(name="app.tasks.send_reminders")
def send_reminders() -> int:
    """Напоминание о бронях, которые начнутся в ближайшие REMINDER_MINUTES минут.
    Запускается Celery beat раз в минуту; флаг reminder_sent исключает дубли."""
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(minutes=settings.reminder_minutes)
    sent = 0
    with SyncSession() as session:
        bookings = session.scalars(
            select(Booking)
            .where(
                Booking.status == "active",
                Booking.reminder_sent.is_(False),
                Booking.start_time > now,
                Booking.start_time <= horizon,
            )
            .with_for_update(skip_locked=True, of=Booking)
        ).all()
        for b in bookings:
            session.add(Notification(
                user_id=b.user_id, booking_id=b.id, type="reminder",
                message=f"Напоминание: бронь #{b.id} скоро начнётся — {_fmt(b)}",
            ))
            b.reminder_sent = True
            sent += 1
        session.commit()
    return sent
