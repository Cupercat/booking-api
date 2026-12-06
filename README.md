# Room Booking API

Учебный REST API: помещения, бронирование, дополнительные услуги.
FastAPI · PostgreSQL · SQLAlchemy (async) · Alembic · Redis · Celery · Docker Compose · JWT.

## Запуск

```bash
docker compose up --build
```

Поднимутся `db`, `redis`, одноразовый `migrate` (миграции + админ + демо-данные), `api`, `worker`, `beat`.

- Swagger: http://localhost:8000/docs
- Админ по умолчанию: `admin@example.com` / `admin12345` (меняется в `.env`)
- В Swagger нажмите **Authorize**: `username` = email, `password` = пароль.

## Эндпоинты

| Метод | Путь | Описание |
|---|---|---|
| POST | `/auth/register`, `/auth/login` | регистрация, вход (лимит запросов по IP через Redis) |
| GET | `/users/me` | мой профиль |
| GET | `/rooms` | каталог: `q` (ILIKE по названию), `min_price`, `max_price`, `min_capacity`, `max_capacity`, `limit`, `offset`; кеш 5 мин |
| GET | `/rooms/{id}` | помещение |
| GET | `/rooms/{id}/busy` | занятые интервалы (`date_from`, `date_to`, по умолчанию 30 дней вперёд) |
| GET | `/services` | доступные услуги |
| POST | `/bookings` | создать бронь (можно сразу с `services`) |
| GET | `/bookings`, `/bookings/{id}` | мои брони |
| POST | `/bookings/{id}/services` | добавить услуги к брони |
| DELETE | `/bookings/{id}` | отмена брони |
| GET | `/notifications` | мои уведомления |
| * | `/admin/rooms`, `/admin/services` | CRUD (только админ; удаление «мягкое», `is_active=false`) |
| GET | `/admin/bookings` | все брони с фильтрами |

## Как устроено

**Защита от двойных броней** — два уровня:
1. В транзакции берётся `SELECT ... FOR UPDATE` строки помещения: конкурентные брони одного помещения идут по очереди, затем проверяется пересечение.
2. В БД стоит `EXCLUDE USING gist (room_id WITH =, tstzrange(start_time, end_time) WITH &&) WHERE (status = 'active')` (расширение `btree_gist`). Даже при ошибке в приложении БД не пропустит пересечение; нарушение превращается в `409`. Брони «встык» (12:00 конец / 12:00 начало) разрешены, отменённые брони слот не занимают.

**Стоимость:** аренда = `price_per_hour × часы` (дробные часы, округление до копеек) + `Σ цена услуги × количество`. Цена услуги фиксируется в брони в момент заказа, поэтому смена прайса старые брони не затрагивает.

**Redis:** кеш списка помещений (ключ по параметрам запроса, TTL 5 мин, сбрасывается при любых изменениях админом через счётчик версии); rate limit на `/auth/*` — 10 запросов / 60 с на IP (настраивается). Если Redis недоступен, API продолжает работать без кеша и лимитов.

**Celery:** `notify_booking` пишет в `notifications` при создании/отмене брони (с ретраями); `send_reminders` запускается beat раз в минуту и создаёт напоминание за `REMINDER_MINUTES` (по умолчанию 60) до начала, флаг `reminder_sent` исключает дубли.

Время передавайте с часовым поясом (`2026-12-01T10:00:00+03:00`); в БД хранится `timestamptz`.

## Тесты

```bash
docker compose up -d db redis migrate
DATABASE_URL=postgresql+asyncpg://booking:booking@localhost:5432/booking \
REDIS_URL=redis://localhost:6379/0 pytest
```
(для этого у сервиса `db` нужно пробросить порт 5432 или запускать тесты внутри контейнера: `docker compose run --rm api pytest`)
