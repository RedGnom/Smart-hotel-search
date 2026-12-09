"""Маршрут интеллектуального поиска отелей на естественном языке."""

import asyncio
from datetime import date
import os
import threading
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SearchHistory
from app.schemas import HotelDetailOut, ReviewSummary, SearchRequest, SearchResponse, SummarizeBatchRequest
from app.security import sanitize_personal_data
from app.services.booking_service import BookingService, build_gallery_for_record
from app.services.cities import extract_city_from_text
from app.services.llm_service import LLMService
from app.services.provider_101hotels import prefetch_hotel_details_sync
from app.services.ranking_service import score_and_rank_hotels

router = APIRouter(prefix="/api", tags=["search"])


@router.post("/search", response_model=SearchResponse)
async def search_hotels(
    payload: SearchRequest,
    db: Session = Depends(get_db),
) -> SearchResponse:
    """
    Принимает запрос на естественном русском языке, параллельно извлекает параметры
    и подгружает отели (спекулятивный старт), затем ранжирует и сохраняет в историю.
    """
    llm = LLMService()
    booking = BookingService()

    spec_city, _ = extract_city_from_text(payload.query)

    if payload.fast_nlu and spec_city:
        parsed_params = llm._fallback_parse_query(payload.query, date.today())
        llm_mode = "local_fallback"
        raw_hotels = await booking.fetch_hotels_by_city(
            parsed_params.city,
            check_in=parsed_params.check_in,
            check_out=parsed_params.check_out,
            guests=parsed_params.guests,
        )
    elif spec_city:
        local_hint = llm._fallback_parse_query(payload.query, date.today())
        (parsed_params, llm_mode), spec_hotels = await asyncio.gather(
            llm.parse_search_query(payload.query),
            booking.fetch_hotels_by_city(
                spec_city,
                check_in=local_hint.check_in,
                check_out=local_hint.check_out,
                guests=local_hint.guests,
            ),
        )
        if parsed_params.city == spec_city:
            raw_hotels = spec_hotels
        elif parsed_params.city:
            raw_hotels = await booking.fetch_hotels_by_city(
                parsed_params.city,
                check_in=parsed_params.check_in,
                check_out=parsed_params.check_out,
                guests=parsed_params.guests,
            )
        else:
            raw_hotels = []
    else:
        parsed_params, llm_mode = await llm.parse_search_query(payload.query)
        raw_hotels = (
            await booking.fetch_hotels_by_city(
                parsed_params.city,
                check_in=parsed_params.check_in,
                check_out=parsed_params.check_out,
                guests=parsed_params.guests,
            )
            if parsed_params.city
            else []
        )

    if not parsed_params.city:
        return SearchResponse(
            needs_clarification=True,
            clarification_message="Пожалуйста, подскажите, в каком городе вы ищете отель?",
            parsed_params=parsed_params,
            hotels=[],
            total_found=0,
            saved_to_history=False,
            llm_mode=llm_mode,
        )

    hotel_inputs = [(hotel.id, hotel.name, hotel.reviews) for hotel in raw_hotels]
    if payload.defer_llm_reviews:
        summaries = llm.get_instant_review_summaries(hotel_inputs)
    else:
        summaries = await llm.summarize_reviews_batch(hotel_inputs)

    ranked_cards = score_and_rank_hotels(raw_hotels, parsed_params, summaries)

    # Фоновая предзагрузка топ-3 детальных карточек без блокировки ответа
    if (
        booking.settings.booking_provider.lower() == "101hotels"
        and ranked_cards
        and not os.environ.get("PYTEST_CURRENT_TEST")
    ):
        top_ids = [c.id for c in ranked_cards[:3]]
        threading.Thread(target=prefetch_hotel_details_sync, args=(top_ids,), daemon=True).start()

    history_entry = SearchHistory(
        query_sanitized=sanitize_personal_data(payload.query),
        parsed_params_json=parsed_params.model_dump_json(),
        results_count=len(ranked_cards),
    )
    db.add(history_entry)
    db.commit()

    return SearchResponse(
        needs_clarification=False,
        clarification_message=None,
        parsed_params=parsed_params,
        hotels=ranked_cards,
        total_found=len(ranked_cards),
        saved_to_history=True,
        llm_mode=llm_mode,
    )


@router.post("/hotels/summarize", response_model=dict[str, ReviewSummary | None])
async def summarize_hotels_async(payload: SummarizeBatchRequest) -> dict[str, ReviewSummary | None]:
    """Асинхронно подгружает живые отзывы и догенерирует выжимки через Gemini для показанных карточек."""
    booking = BookingService()
    llm = LLMService()
    hotels = await booking.get_hotels_by_ids(payload.hotel_ids, load_reviews=True)
    return await llm.summarize_reviews_batch(
        [(h.id, h.name, h.reviews) for h in hotels]
    )


@router.get("/hotels/{hotel_id}", response_model=HotelDetailOut)
async def get_hotel_detail(
    hotel_id: str,
    match_score: int = Query(default=90, ge=0, le=100),
) -> HotelDetailOut:
    """Возвращает детальную карточку конкретного объекта размещения для просмотра внутри сайта."""
    booking = BookingService()
    llm = LLMService()

    hotel = await booking.get_hotel_by_id(hotel_id)
    if hotel is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Объект размещения не найден",
        )

    summary = await llm.summarize_reviews(hotel.id, hotel.name, hotel.reviews)
    reviews_count = (
        hotel.reviews_total_reported
        if hotel.reviews_total_reported is not None
        else len(hotel.reviews)
    )
    return HotelDetailOut(
        id=hotel.id,
        name=hotel.name,
        property_type=hotel.property_type,
        city=hotel.city,
        address=hotel.address,
        price_per_night=hotel.price_per_night,
        rating=hotel.rating,
        rating_scale=hotel.rating_scale,
        available_rooms=hotel.available_rooms,
        image_url=hotel.image_url,
        description=hotel.description,
        amenities=hotel.amenities,
        reviews_count=reviews_count,
        review_summary=summary,
        match_score=match_score,
        match_reasons=[],
        booking_url=hotel.booking_url,
        max_guests=hotel.max_guests,
        gallery_urls=build_gallery_for_record(hotel),
        reviews=hotel.reviews,
        aspect_scores=hotel.aspect_scores,
        source_provider=hotel.source_provider,
    )
