from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://booking:booking@localhost:5432/booking"
    redis_url: str = "redis://localhost:6379/0"
    secret_key: str = "dev-secret-change-me"
    access_token_expire_minutes: int = 60
    rooms_cache_ttl: int = 300  # 5 минут
    auth_rate_limit: int = 10  # запросов
    auth_rate_window: int = 60  # секунд
    reminder_minutes: int = 60  # за сколько минут напоминать о брони
    admin_email: str | None = None
    admin_password: str | None = None

    @property
    def sync_database_url(self) -> str:
        """URL для Celery и Alembic-подобных синхронных задач."""
        return self.database_url.replace("+asyncpg", "+psycopg2")


settings = Settings()
