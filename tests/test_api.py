"""Интеграционные тесты. Нужны запущенные PostgreSQL и Redis с применёнными миграциями:
    docker compose up -d db redis migrate && pytest
(DATABASE_URL / REDIS_URL берутся из .env; для запуска с хоста укажите localhost.)"""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.main import app

pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest.fixture(scope="module")
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def make_user(client):
    email = f"{uuid.uuid4().hex[:8]}@example.com"
    await client.post("/auth/register", json={"email": email, "password": "password123", "full_name": "T"})
    r = await client.post("/auth/login", data={"username": email, "password": "password123"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def admin_headers(client):
    import os
    r = await client.post("/auth/login", data={
        "username": os.getenv("ADMIN_EMAIL", "admin@example.com"),
        "password": os.getenv("ADMIN_PASSWORD", "admin12345")})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def slot(days=30, hours=2):
    start = (datetime.now(timezone.utc) + timedelta(days=days)).replace(minute=0, second=0, microsecond=0)
    return start, start + timedelta(hours=hours)


async def new_room(client, price="1000.00"):
    h = await admin_headers(client)
    r = await client.post("/admin/rooms", headers=h, json={
        "name": f"Room {uuid.uuid4().hex[:6]}", "address": "x", "capacity": 10, "price_per_hour": price})
    return r.json()["id"]


async def test_price_and_overlap(client):
    h = await make_user(client)
    room = await new_room(client)
    s, e = slot()
    r = await client.post("/bookings", headers=h, json={
        "room_id": room, "start_time": s.isoformat(), "end_time": e.isoformat(),
        "services": [{"service_id": 1, "quantity": 2}]})
    assert r.status_code == 201, r.text
    assert r.json()["rental_price"] == "2000.00"
    assert r.json()["total_price"] == "3000.00"  # + 2 x «Проектор» (500)

    r2 = await client.post("/bookings", headers=h, json={
        "room_id": room, "start_time": (s + timedelta(hours=1)).isoformat(),
        "end_time": (e + timedelta(hours=1)).isoformat()})
    assert r2.status_code == 409

    # после отмены слот снова свободен
    assert (await client.delete(f"/bookings/{r.json()['id']}", headers=h)).status_code == 200
    r3 = await client.post("/bookings", headers=h, json={
        "room_id": room, "start_time": s.isoformat(), "end_time": e.isoformat()})
    assert r3.status_code == 201


async def test_concurrent_bookings_only_one_wins(client):
    users = [await make_user(client) for _ in range(10)]
    room = await new_room(client)
    s, e = slot(days=40)
    body = {"room_id": room, "start_time": s.isoformat(), "end_time": e.isoformat()}
    results = await asyncio.gather(*(client.post("/bookings", headers=h, json=body) for h in users))
    codes = sorted(r.status_code for r in results)
    assert codes == [201] + [409] * 9, codes


async def test_search_and_auth_required(client):
    assert (await client.get("/bookings")).status_code == 401
    r = await client.get("/rooms", params={"q": "альфа"})
    assert r.status_code == 200


async def test_busy_slots(client):
    h = await make_user(client)
    room = await new_room(client)
    s, e = slot(days=50)
    await client.post("/bookings", headers=h, json={
        "room_id": room, "start_time": s.isoformat(), "end_time": e.isoformat()})
    r = await client.get(f"/rooms/{room}/busy", params={
        "date_from": (s - timedelta(hours=1)).isoformat(),
        "date_to": (e + timedelta(hours=1)).isoformat()})
    assert r.status_code == 200 and len(r.json()) == 1
