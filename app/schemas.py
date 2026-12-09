"""Pydantic-схемы запросов и ответов API."""

from datetime import date, datetime
from typing import Literal
from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    """Запрос на поиск отелей на естественном языке."""

    query: str = Field(min_length=1, max_length=1000)
    defer_llm_reviews: bool = False
    fast_nlu: bool = False


class SummarizeBatchRequest(BaseModel):
    """Запрос на асинхронную догенерацию LLM-выжимок отзывов для карточек."""

    hotel_ids: list[str] = Field(min_length=1, max_length=20)


class ParsedSearchParams(BaseModel):
    """Структурированные параметры поездки, извлечённые из текста запроса."""

    city: str | None = None
    city_corrected_from: str | None = None
    check_in: date | None = None
    check_out: date | None = None
    guests: int = 2
    budget_max: int | None = None
    budget_mode: Literal["exact", "budget", "luxury", "any"] = "any"
    property_type: Literal["hotel", "apartment", "any"] = "any"
    wishes: list[str] = Field(default_factory=list)


class ReviewSummary(BaseModel):
    """Выжимка отзывов гостей, сформированная LLM или локальным анализатором."""

    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    source: Literal["llm", "analyzer"] = "analyzer"


class HotelCard(BaseModel):
    """Карточка объекта размещения в поисковой выдаче."""

    id: str
    name: str
    property_type: Literal["hotel", "apartment"]
    city: str
    address: str
    price_per_night: int
    rating: float
    rating_scale: int = 5
    available_rooms: int
    image_url: str
    description: str
    amenities: list[str] = Field(default_factory=list)
    reviews_count: int
    review_summary: ReviewSummary | None = None
    match_score: int = Field(ge=0, le=100)
    match_reasons: list[str] = Field(default_factory=list)
    booking_url: str


class HotelDetailOut(HotelCard):
    """Подробная карточка объекта размещения для просмотра внутри нашего сайта."""

    max_guests: int
    gallery_urls: list[str] = Field(default_factory=list)
    reviews: list[str] = Field(default_factory=list)
    aspect_scores: dict[str, float] = Field(default_factory=dict)
    check_in_time: str = "14:00"
    check_out_time: str = "12:00"
    source_provider: str = "smart_hotel_search"


class SearchResponse(BaseModel):
    """Ответ на поисковый запрос пользователя."""

    needs_clarification: bool = False
    clarification_message: str | None = None
    parsed_params: ParsedSearchParams
    hotels: list[HotelCard] = Field(default_factory=list)
    total_found: int = 0
    saved_to_history: bool = False
    llm_mode: Literal["external_llm", "local_fallback"] = "local_fallback"


class HistoryItemOut(BaseModel):
    """Элемент сохранённой истории запросов."""

    id: int
    query_sanitized: str
    parsed_params: ParsedSearchParams
    results_count: int
    created_at: datetime
