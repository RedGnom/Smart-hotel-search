"""Точка входа FastAPI-приложения smart_hotel_search."""

from contextlib import asynccontextmanager
import os
from pathlib import Path
import threading

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.database import Base, engine
from app.routers import history, search
from app.security import RateLimitMiddleware, SecurityHeadersMiddleware
from app.services.provider_101hotels import prewarm_top_cities_sync

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Создаёт таблицы в БД и запускает фоновый прогрев популярных городов."""
    Base.metadata.create_all(bind=engine)
    settings = get_settings()
    if (
        settings.booking_provider.lower() == "101hotels"
        and not os.environ.get("PYTEST_CURRENT_TEST")
    ):
        threading.Thread(target=prewarm_top_cities_sync, daemon=True).start()
    yield


def create_app() -> FastAPI:
    """Фабрика FastAPI-приложения."""
    settings = get_settings()
    application = FastAPI(
        title="smart_hotel_search",
        description="Веб-сервис интеллектуального подбора отелей и апартаментов по запросам на естественном языке",
        version="1.0.0",
        lifespan=lifespan,
    )

    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(
        RateLimitMiddleware,
        max_requests=settings.rate_limit_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )

    application.include_router(search.router)
    application.include_router(history.router)

    @application.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "app": settings.app_name}

    if FRONTEND_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

        @application.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(str(FRONTEND_DIR / "index.html"))

    return application


app = create_app()
