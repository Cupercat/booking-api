import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.models import Booking, Room
from app.redis_client import redis
from app.schemas import BusySlot, RoomOut

log = logging.getLogger(__name__)
router = APIRouter(prefix="/rooms", tags=["rooms"])

CACHE_VERSION_KEY = "rooms:cache_version"


async def invalidate_rooms_cache() -> None:
    """Меняем «версию» ключей: все старые записи кеша перестают использоваться
    и сами истекают по TTL."""
    try:
        await redis.incr(CACHE_VERSION_KEY)
    except Exception:
        log.warning("Cannot invalidate rooms cache", exc_info=True)


async def _cache_key(params: dict) -> str:
    version = await redis.get(CACHE_VERSION_KEY) or "0"
    digest = hashlib.sha1(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()
    return f"rooms:list:{version}:{digest}"


@router.get("", response_model=list[RoomOut])
async def list_rooms(
    q: str | None = Query(None, description="Поиск по названию (ILIKE)"),
    min_price: Decimal | None = Query(None, ge=0),
    max_price: Decimal | None = Query(None, ge=0),
    min_capacity: int | None = Query(None, ge=1),
    max_capacity: int | None = Query(None, ge=1),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    params = dict(
        q=q, min_price=min_price, max_price=max_price, min_capacity=min_capacity,
        max_capacity=max_capacity, limit=limit, offset=offset,
    )
    key = None
    try:
        key = await _cache_key(params)
        cached = await redis.get(key)
        if cached is not None:
            return json.loads(cached)
    except Exception:
        log.warning("Rooms cache read failed", exc_info=True)

    stmt = select(Room).where(Room.is_active.is_(True))
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(Room.name.ilike(f"%{escaped}%", escape="\\"))
    if min_price is not None:
        stmt = stmt.where(Room.price_per_hour >= min_price)
    if max_price is not None:
        stmt = stmt.where(Room.price_per_hour <= max_price)
    if min_capacity is not None:
        stmt = stmt.where(Room.capacity >= min_capacity)
    if max_capacity is not None:
        stmt = stmt.where(Room.capacity <= max_capacity)
    stmt = stmt.order_by(Room.id).limit(limit).offset(offset)

    rooms = (await session.scalars(stmt)).all()
    payload = [RoomOut.model_validate(r) for r in rooms]
    if key:
        try:
            await redis.set(
                key, json.dumps(jsonable_encoder(payload)), ex=settings.rooms_cache_ttl
            )
        except Exception:
            log.warning("Rooms cache write failed", exc_info=True)
    return payload


@router.get("/{room_id}", response_model=RoomOut)
async def get_room(room_id: int, session: AsyncSession = Depends(get_session)):
    room = await session.get(Room, room_id)
    if room is None or not room.is_active:
        raise HTTPException(404, "Помещение не найдено")
    return room


@router.get("/{room_id}/busy", response_model=list[BusySlot],
            summary="Занятые интервалы помещения")
async def room_busy_slots(
    room_id: int,
    date_from: datetime | None = Query(None, description="Начало периода (с часовым поясом); по умолчанию — сейчас"),
    date_to: datetime | None = Query(None, description="Конец периода; по умолчанию — через 30 дней"),
    session: AsyncSession = Depends(get_session),
):
    """Активные брони без данных о людях — чтобы заранее видеть свободное время."""
    room = await session.get(Room, room_id)
    if room is None or not room.is_active:
        raise HTTPException(404, "Помещение не найдено")
    now = datetime.now(timezone.utc)
    start = date_from or now
    end = date_to or (start + timedelta(days=30))
    if start.tzinfo is None or end.tzinfo is None:
        raise HTTPException(422, "Укажите время с часовым поясом, например 2026-12-01T10:00:00+03:00")
    if end <= start:
        raise HTTPException(422, "date_to должен быть позже date_from")
    if end - start > timedelta(days=92):
        raise HTTPException(422, "Период не больше 92 дней")
    rows = await session.execute(
        select(Booking.start_time, Booking.end_time)
        .where(
            Booking.room_id == room_id,
            Booking.status == "active",
            Booking.start_time < end,
            Booking.end_time > start,
        )
        .order_by(Booking.start_time)
    )
    return [BusySlot(start_time=a, end_time=b) for a, b in rows.all()]
