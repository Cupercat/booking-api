import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import get_current_user
from app.models import Booking, BookingService, Room, Service, User
from app.pricing import rental_cost, services_cost
from app.schemas import BookingCreate, BookingOut, BookingServiceOut, BookingServicesAdd, ServiceItemIn
from app.tasks.celery_app import celery_app

log = logging.getLogger(__name__)
router = APIRouter(prefix="/bookings", tags=["bookings"])

OVERLAP_MSG = "Помещение уже занято на это время"


def booking_to_out(b: Booking) -> BookingOut:
    return BookingOut(
        id=b.id,
        user_id=b.user_id,
        room_id=b.room_id,
        room_name=b.room.name,
        start_time=b.start_time,
        end_time=b.end_time,
        status=b.status,
        rental_price=b.rental_price,
        services_price=b.total_price - b.rental_price,
        total_price=b.total_price,
        services=[
            BookingServiceOut(
                service_id=i.service_id, name=i.service.name,
                quantity=i.quantity, unit_price=i.unit_price,
            )
            for i in b.items
        ],
        created_at=b.created_at,
    )


async def _enqueue_notification(booking_id: int, event: str) -> None:
    """Постановка задачи в Celery. Сбой брокера не должен ломать бронирование."""
    try:
        await asyncio.to_thread(
            celery_app.send_task, "app.tasks.notify_booking", args=[booking_id, event]
        )
    except Exception:
        log.warning("Cannot enqueue notification for booking %s", booking_id, exc_info=True)


def _merge(items: list[ServiceItemIn]) -> dict[int, int]:
    merged: dict[int, int] = defaultdict(int)
    for it in items:
        merged[it.service_id] += it.quantity
    return merged


async def _load_services(session: AsyncSession, ids: set[int]) -> dict[int, Service]:
    if not ids:
        return {}
    rows = await session.scalars(
        select(Service).where(Service.id.in_(ids), Service.is_active.is_(True))
    )
    found = {s.id: s for s in rows}
    missing = ids - found.keys()
    if missing:
        raise HTTPException(404, f"Услуги не найдены: {sorted(missing)}")
    return found


def _recalc_total(b: Booking) -> None:
    b.total_price = b.rental_price + services_cost([(i.unit_price, i.quantity) for i in b.items])


def _is_overlap_error(e: IntegrityError) -> bool:
    return "ex_bookings_no_overlap" in str(e.orig)


@router.post("", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
async def create_booking(
    data: BookingCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if data.start_time <= datetime.now(timezone.utc):
        raise HTTPException(422, "Нельзя бронировать на время в прошлом")

    # Блокируем строку помещения: параллельные брони одного помещения
    # выстраиваются в очередь, проверка пересечений безопасна.
    room = await session.scalar(
        select(Room).where(Room.id == data.room_id, Room.is_active.is_(True)).with_for_update()
    )
    if room is None:
        raise HTTPException(404, "Помещение не найдено")

    overlap = await session.scalar(
        select(Booking.id).where(
            Booking.room_id == room.id,
            Booking.status == "active",
            Booking.start_time < data.end_time,
            Booking.end_time > data.start_time,
        ).limit(1)
    )
    if overlap:
        raise HTTPException(status.HTTP_409_CONFLICT, OVERLAP_MSG)

    merged = _merge(data.services)
    services = await _load_services(session, set(merged))

    rental = rental_cost(room.price_per_hour, data.start_time, data.end_time)
    booking = Booking(
        user_id=user.id, room=room, room_id=room.id,
        start_time=data.start_time, end_time=data.end_time,
        status="active", rental_price=rental, total_price=rental,
        items=[
            BookingService(service=services[sid], quantity=qty, unit_price=services[sid].price)
            for sid, qty in merged.items()
        ],
    )
    _recalc_total(booking)
    session.add(booking)
    try:
        await session.commit()  # если вдруг проверка выше пропустила — сработает EXCLUDE в БД
    except IntegrityError as e:
        await session.rollback()
        if _is_overlap_error(e):
            raise HTTPException(status.HTTP_409_CONFLICT, OVERLAP_MSG)
        raise
    await session.refresh(booking)
    await _enqueue_notification(booking.id, "created")
    return booking_to_out(booking)


@router.get("", response_model=list[BookingOut], summary="Мои брони")
async def my_bookings(
    status_: str | None = Query(None, alias="status", pattern="^(active|cancelled)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Booking).where(Booking.user_id == user.id)
    if status_:
        stmt = stmt.where(Booking.status == status_)
    stmt = stmt.order_by(Booking.start_time.desc()).limit(limit).offset(offset)
    return [booking_to_out(b) for b in (await session.scalars(stmt)).all()]


async def _get_own_booking(
    session: AsyncSession, booking_id: int, user: User, lock: bool = False
) -> Booking:
    stmt = select(Booking).where(Booking.id == booking_id)
    if lock:
        stmt = stmt.with_for_update()
    booking = await session.scalar(stmt)
    # чужие брони скрываем под 404; админ видит любые
    if booking is None or (booking.user_id != user.id and not user.is_admin):
        raise HTTPException(404, "Бронь не найдена")
    return booking


@router.get("/{booking_id}", response_model=BookingOut)
async def get_booking(
    booking_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return booking_to_out(await _get_own_booking(session, booking_id, user))


@router.post("/{booking_id}/services", response_model=BookingOut,
             summary="Добавить услуги к существующей брони")
async def add_services(
    booking_id: int,
    data: BookingServicesAdd,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    booking = await _get_own_booking(session, booking_id, user, lock=True)
    if booking.status != "active":
        raise HTTPException(409, "Бронь отменена")
    if booking.start_time <= datetime.now(timezone.utc):
        raise HTTPException(409, "Бронь уже началась, изменить услуги нельзя")

    merged = _merge(data.services)
    services = await _load_services(session, set(merged))
    existing = {i.service_id: i for i in booking.items}
    for sid, qty in merged.items():
        if sid in existing:
            existing[sid].quantity += qty
        else:
            booking.items.append(
                BookingService(service=services[sid], quantity=qty, unit_price=services[sid].price)
            )
    _recalc_total(booking)
    await session.commit()
    await session.refresh(booking)
    return booking_to_out(booking)


@router.delete("/{booking_id}", response_model=BookingOut, summary="Отменить бронь")
async def cancel_booking(
    booking_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    booking = await _get_own_booking(session, booking_id, user, lock=True)
    if booking.status == "cancelled":
        raise HTTPException(409, "Бронь уже отменена")
    if booking.start_time <= datetime.now(timezone.utc):
        raise HTTPException(409, "Бронь уже началась, отменить нельзя")
    booking.status = "cancelled"
    await session.commit()
    await _enqueue_notification(booking.id, "cancelled")
    return booking_to_out(booking)
