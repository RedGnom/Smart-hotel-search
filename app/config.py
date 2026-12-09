"""Конфигурация приложения smart_hotel_search через переменные окружения."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Параметры конфигурации ИС smart_hotel_search."""

    app_name: str = "smart_hotel_search"
    secret_key: str = "dev-secret-key-change-in-production"
    access_token_expire_minutes: int = 1440

    database_url: str = "sqlite:///./smart_hotel_search.db"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-lite-latest"
    llm_timeout_seconds: float = 6.0

    booking_provider: str = "101hotels"
    booking_api_url: str = "https://101hotels.com"
    booking_timeout_seconds: float = 8.0

    rate_limit_requests: int = 60
    rate_limit_window_seconds: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Возвращает кешированный экземпляр настроек."""
    return Settings()
