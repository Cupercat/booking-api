from fastapi import FastAPI

from app.routers import admin, auth, bookings, notifications, rooms, services

app = FastAPI(
    title="Room Booking API",
    version="1.0.0",
    description="Бронирование помещений и заказ дополнительных услуг (учебный проект).",
)

app.include_router(auth.router)
app.include_router(rooms.router)
app.include_router(services.router)
app.include_router(bookings.router)
app.include_router(notifications.router)
app.include_router(admin.router)


@app.get("/health", tags=["health"])
async def health():
    return {"status": "ok"}
