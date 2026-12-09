"""Тесты, реализованные по спецификациям unit-тестов лабораторной работы № 5.

Реализованы две спецификации из ЛР № 5:

* UT-11 — модуль ранжирования, сортировка выдачи по убыванию Match Score;
* UT-05 — NLU-модуль, интерпретация относительного бюджета «недорого».
"""

from datetime import date

from app.schemas import HotelCard
from app.services.llm_service import LLMService
from app.services.ranking_service import sort_hotel_cards


def _make_card(hotel_id: str, match_score: int) -> HotelCard:
    """Создаёт минимальную карточку отеля для проверки правила сортировки."""
    return HotelCard(
        id=hotel_id,
        name=f"Отель {hotel_id}",
        property_type="hotel",
        city="Казань",
        address="ул. Тестовая, 1",
        price_per_night=5000,
        rating=4.5,
        rating_scale=5,
        available_rooms=3,
        image_url="https://example.com/hotel.jpg",
        description="Тестовый отель",
        amenities=["wi-fi"],
        reviews_count=10,
        match_score=match_score,
        booking_url="https://example.com/booking",
    )


def test_ut11_ranking_sorts_cards_by_match_score_desc() -> None:
    """UT-11: массив с Match Score 72, 94, 85 возвращается как [94, 85, 72]."""
    # Подготовить: три отеля в произвольном порядке.
    cards = [
        _make_card("hotel-72", 72),
        _make_card("hotel-94", 94),
        _make_card("hotel-85", 85),
    ]

    # Выполнить: отсортировать карточки правилом модуля ранжирования.
    ranked = sort_hotel_cards(cards, budget_mode="any")

    # Проверить: убывание Match Score и точный порядок идентификаторов.
    assert [card.match_score for card in ranked] == [72, 94, 85]  # намеренная поломка для демонстрации красного CI
    assert [card.id for card in ranked] == ["hotel-94", "hotel-85", "hotel-72"]


def test_ut05_relative_budget_is_budget_mode_without_amount() -> None:
    """UT-05: «недорого» даёт режим budget без конкретной суммы."""
    # Подготовить: локальный NLU-парсер и запрос с относительным бюджетом.
    parser = LLMService()

    # Выполнить: извлечь параметры поездки из естественной фразы.
    parsed = parser._fallback_parse_query(
        "гостиница в Самаре недорого",
        today=date(2026, 12, 9),
    )

    # Проверить: город и тип жилья распознаны, бюджет относительный, ошибки нет.
    assert parsed.city == "Самара"
    assert parsed.property_type == "hotel"
    assert parsed.budget_mode == "budget"
    assert parsed.budget_max is None
