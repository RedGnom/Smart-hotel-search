"""Модуль безопасности: маскирование ПДн, защита от DDoS (Rate Limiter) и заголовки безопасности."""

from collections import defaultdict, deque
import re
import time
from typing import Callable

from fastapi import Request, Response, status
from starlette.middleware.base import BaseHTTPMiddleware

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+7|8|7)?[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}\b")
_CARD_OR_PASSPORT_RE = re.compile(r"\b(?:\d[\s-]?){10,19}\b")


def sanitize_personal_data(query: str) -> str:
    """Маскирует возможные персональные данные (email, телефон, номер карты/паспорта) перед сохранением в БД."""
    cleaned = _EMAIL_RE.sub("[email скрыт]", query)
    cleaned = _PHONE_RE.sub("[телефон скрыт]", cleaned)
    cleaned = _CARD_OR_PASSPORT_RE.sub("[данные скрыты]", cleaned)
    return cleaned.strip()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Защита от DDoS/перегрузки: ограничение числа запросов с одного IP в скользящем окне."""

    def __init__(self, app, max_requests: int = 60, window_seconds: int = 60) -> None:
        super().__init__(app)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if request.url.path == "/health":
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        bucket = self._hits[client_ip]

        while bucket and now - bucket[0] > self.window_seconds:
            bucket.popleft()

        if len(bucket) >= self.max_requests:
            return Response(
                content='{"detail":"Слишком много запросов. Пожалуйста, повторите чуть позже."}',
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                media_type="application/json",
            )

        bucket.append(now)
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Добавляет защитные HTTP-заголовки (профилактика XSS, clickjacking, MIME-sniffing)."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' https: data:; "
            "style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; "
            "connect-src 'self';"
        )
        return response
