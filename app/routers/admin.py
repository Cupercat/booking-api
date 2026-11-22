from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import require_admin
from app.models import Booking, Room, Service
from app.routers.bookings import booking_to_out
from app.routers.rooms import invalidate_rooms_cache
from app.schemas import (
    BookingOut, RoomCreate, RoomOut, RoomUpdate, ServiceCreate, ServiceOut, ServiceUpdate,
)

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


# ---------- rooms ----------
@router.get("/rooms", response_model=list[RoomOut], summary="Все помещения, включая скрытые")
async def admin_list_rooms(session: AsyncSession = Depends(get_session)):
    return (await session.scalars(select(Room).order_by(Room.id))).all()


@router.post("/rooms", response_model=RoomOut, status_code=status.HTTP_201_CREATED)
async def create_room(data: RoomCreate, session: AsyncSession = Depends(get_session)):
    room = Room(**data.model_dump())
    session.add(room)
    await session.commit()
    await invalidate_rooms_cache()
    return room


@router.patch("/rooms/{room_id}", response_model=RoomOut)
async def update_room(room_id: int, data: RoomUpdate, session: AsyncSession = Depends(get_session)):
    room = await session.get(Room, room_id)
    if room is None:
        raise HTTPException(404, "Помещение не найдено")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(room, field, value)
    await session.commit()
    await invalidate_rooms_cache()
    return room


@router.delete("/rooms/{room_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Удалить помещение (мягкое удаление)")
async def delete_room(room_id: int, session: AsyncSession = Depends(get_session)):
    room = await session.get(Room, room_id)
    if room is None:
        raise HTTPException(404, "Помещение не найдено")
    room.is_active = False
    await session.commit()
    await invalidate_rooms_cache()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- services ----------
@router.get("/services", response_model=list[ServiceOut], summary="Все услуги, включая скрытые")
async def admin_list_services(session: AsyncSession = Depends(get_session)):
    return (await session.scalars(select(Service).order_by(Service.id))).all()


@router.post("/services", response_model=ServiceOut, status_code=status.HTTP_201_CREATED)
async def create_service(data: ServiceCreate, session: AsyncSession = Depends(get_session)):
    service = Service(**data.model_dump())
    session.add(service)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "Услуга с таким названием уже есть")
    return service


@router.patch("/services/{service_id}", response_model=ServiceOut)
async def update_service(
    service_id: int, data: ServiceUpdate, session: AsyncSession = Depends(get_session)
):
    service = await session.get(Service, service_id)
    if service is None:
        raise HTTPException(404, "Услуга не найдена")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(service, field, value)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "Услуга с таким названием уже есть")
    return service


@router.delete("/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Удалить услугу (мягкое удаление)")
async def delete_service(service_id: int, session: AsyncSession = Depends(get_session)):
    service = await session.get(Service, service_id)
    if service is None:
        raise HTTPException(404, "Услуга не найдена")
    service.is_active = False
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- bookings ----------
@router.get("/bookings", response_model=list[BookingOut])
async def admin_list_bookings(
    room_id: int | None = None,
    user_id: int | None = None,
    status_: str | None = Query(None, alias="status", pattern="^(active|cancelled)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Booking)
    if room_id is not None:
        stmt = stmt.where(Booking.room_id == room_id)
    if user_id is not None:
        stmt = stmt.where(Booking.user_id == user_id)
    if status_:
        stmt = stmt.where(Booking.status == status_)
    stmt = stmt.order_by(Booking.start_time.desc()).limit(limit).offset(offset)
    return [booking_to_out(b) for b in (await session.scalars(stmt)).all()]
