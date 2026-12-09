"""Алгоритм расчёта match score и ранжирования отелей (smart_hotel_search)."""

from statistics import mean

from app.schemas import HotelCard, ParsedSearchParams, ReviewSummary
from app.services.booking_service import HotelRecord


def sort_hotel_cards(cards: list[HotelCard], budget_mode: str) -> list[HotelCard]:
    """Сортирует карточки по убыванию Match Score с учётом режима бюджета.

    Выделено в отдельную функцию, чтобы правило сортировки можно было
    проверить unit-тестом UT-11 из лабораторной работы № 5.
    """
    if budget_mode == "budget":
        cards.sort(key=lambda c: (-c.match_score, c.price_per_night))
    elif budget_mode == "luxury":
        cards.sort(key=lambda c: (-c.match_score, -c.price_per_night))
    else:
        cards.sort(key=lambda c: (-c.match_score, -c.rating))
    return cards


def score_and_rank_hotels(
    records: list[HotelRecord],
    params: ParsedSearchParams,
    summaries: dict[str, ReviewSummary | None],
) -> list[HotelCard]:
    """
    Рассчитывает match_score (0–100) для каждого объекта и сортирует по убыванию соответствия.

    Учитывает:
    - тип жилья (отель / апартаменты);
    - вместимость по числу гостей;
    - бюджет (точный потолок либо средняя цена по городу для "недорого"/"подешевле");
    - совпадение пожеланий пользователя с удобствами, описанием и отзывами;
    - рейтинг объекта.
    """
    if not records:
        return []

    avg_city_price = mean(r.price_per_night for r in records)
    max_city_price = max(r.price_per_night for r in records)

    # При "недорого"/"подешевле" оставляем не дороже средней цены, если набирается достаточно вариантов
    filtered = records
    if params.budget_mode == "budget":
        affordable = [r for r in records if r.price_per_night <= avg_city_price * 1.15]
        if len(affordable) >= 4 or len(affordable) == len(records):
            filtered = affordable

    cards: list[HotelCard] = []
    for hotel in filtered:
        score = 35.0
        reasons: list[str] = [f"Город: {hotel.city}"]

        # 1. Тип жилья (до +15)
        if params.property_type == "any":
            score += 12
        elif hotel.property_type == params.property_type:
            score += 15
            label = "Отель" if hotel.property_type == "hotel" else "Апартаменты"
            reasons.append(f"Формат: {label}")
        else:
            score -= 10

        # 2. Вместимость (до +10)
        if hotel.max_guests >= params.guests and hotel.available_rooms > 0:
            score += 10
        else:
            score -= 20

        # 3. Бюджет (до +20)
        if params.budget_mode == "exact" and params.budget_max:
            if hotel.price_per_night <= params.budget_max:
                score += 20
                reasons.append(f"В бюджете до {params.budget_max} ₽")
            else:
                over_ratio = (hotel.price_per_night - params.budget_max) / max(params.budget_max, 1)
                score -= min(25, over_ratio * 40)
        elif params.budget_mode == "budget":
            cheapness = 1.0 - (hotel.price_per_night / max(max_city_price, 1))
            score += 10 + cheapness * 12
            reasons.append("Доступная цена по городу")
        elif params.budget_mode == "luxury":
            if hotel.price_per_night >= avg_city_price:
                score += 16
                reasons.append("Повышенный класс")
            else:
                score += 4
        else:
            score += 12

        # 4. Пожелания из запроса + реальные аспектные оценки отзывов (до +20)
        searchable_blob = " ".join(
            [hotel.description.lower(), " ".join(hotel.amenities).lower(), " ".join(hotel.reviews).lower()]
        )
        aspect_map = {
            "тишина": "Тишина",
            "завтрак": "Питание",
            "центр": "Расположение",
            "метро": "Расположение",
        }
        if params.wishes:
            matched_wishes = [
                wish
                for wish in params.wishes
                if wish in hotel.amenities or any(part in searchable_blob for part in wish.split())
            ]
            ratio = len(matched_wishes) / len(params.wishes)
            score += ratio * 18

            # Учёт реальных оценок гостей по аспектам (как в модели MatchScore команды)
            aspect_hits = [
                hotel.aspect_scores[aspect_map[w]]
                for w in params.wishes
                if w in aspect_map and aspect_map[w] in hotel.aspect_scores
            ]
            if aspect_hits:
                mean_aspect = sum(aspect_hits) / len(aspect_hits)
                score += (mean_aspect - 7.0) * 1.5
                if any(val < 5.5 for val in aspect_hits):
                    score -= 12

            if matched_wishes:
                reasons.append("Учтены пожелания: " + ", ".join(matched_wishes[:3]))
        else:
            score += 12

        # 5. Рейтинг гостей (до +8, нормализация для 5- и 10-балльной шкалы)
        rating_10 = hotel.rating if hotel.rating_scale == 10 else hotel.rating * 2.0
        score += max(0.0, (rating_10 - 7.0) / 3.0) * 8

        final_score = max(1, min(99, round(score)))
        reviews_count = (
            hotel.reviews_total_reported
            if hotel.reviews_total_reported is not None
            else len(hotel.reviews)
        )
        cards.append(
            HotelCard(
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
                review_summary=summaries.get(hotel.id),
                match_score=final_score,
                match_reasons=reasons,
                booking_url=hotel.booking_url,
            )
        )

    return sort_hotel_cards(cards, params.budget_mode)
