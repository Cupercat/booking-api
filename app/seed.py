"""Создаёт администратора (из ADMIN_EMAIL / ADMIN_PASSWORD) и демо-данные. Идемпотентно."""
import asyncio

from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal, engine
from app.models import Room, Service, User
from app.security import hash_password

DEMO_ROOMS = [
    dict(name="Переговорная «Альфа»", description="Для встреч до 8 человек", address="ул. Тверская, 1", capacity=8, price_per_hour=1500),
    dict(name="Конференц-зал «Омега»", description="Большой зал с трибуной", address="ул. Арбат, 10", capacity=50, price_per_hour=6000),
    dict(name="Коворкинг-кабинет", description="Тихий кабинет", address="Невский пр., 20", capacity=4, price_per_hour=800),
]
DEMO_SERVICES = [
    dict(name="Проектор", description="Проектор и экран", price=500),
    dict(name="Уборка", description="Уборка после мероприятия", price=1000),
    dict(name="Кофе-брейк", description="Кофе и закуски, цена за персону", price=250),
]


async def main() -> None:
    async with SessionLocal() as session:
        if settings.admin_email and settings.admin_password:
            email = settings.admin_email.lower()
            if not await session.scalar(select(User.id).where(User.email == email)):
                session.add(User(email=email, full_name="Administrator", is_admin=True,
                                 hashed_password=hash_password(settings.admin_password)))
        if not await session.scalar(select(Room.id).limit(1)):
            session.add_all(Room(**r) for r in DEMO_ROOMS)
        if not await session.scalar(select(Service.id).limit(1)):
            session.add_all(Service(**s) for s in DEMO_SERVICES)
        await session.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
