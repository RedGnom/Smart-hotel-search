"""Автоматические тесты функциональных, нефункциональных и безопасностных требований."""

from datetime import date, timedelta
import json
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.config import get_settings
from app.services.llm_service import LLMService


def test_health_and_frontend_security_headers(test_client: TestClient) -> None:
    health = test_client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["app"] == "smart_hotel_search"

    index = test_client.get("/")
    assert index.status_code == 200
    assert "smart_hotel_search" in index.text
    assert "auth-modal" not in index.text
    assert index.headers.get("X-Content-Type-Options") == "nosniff"
    assert index.headers.get("X-Frame-Options") == "DENY"
    assert "Content-Security-Policy" in index.headers


def test_search_history_auto_save_and_pii_masking(test_client: TestClient) -> None:
    assert test_client.get("/api/history").json() == []

    # Поиск с ПДн (телефон/email) должен маскироваться при сохранении
    search_resp = test_client.post(
        "/api/search",
        json={"query": "Отель в Казани на 2 дня, звоните +7 912 345-67-89 или test@example.com"},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["saved_to_history"] is True

    hist = test_client.get("/api/history").json()
    assert len(hist) == 1
    assert "+7 912 345-67-89" not in hist[0]["query_sanitized"]
    assert "test@example.com" not in hist[0]["query_sanitized"]
    assert "[телефон скрыт]" in hist[0]["query_sanitized"]
    assert "[email скрыт]" in hist[0]["query_sanitized"]

    del_resp = test_client.delete(f"/api/history/{hist[0]['id']}")
    assert del_resp.status_code == 204
    assert test_client.get("/api/history").json() == []

    missing_del = test_client.delete("/api/history/999999")
    assert missing_del.status_code == 404


def test_search_missing_city_clarification(test_client: TestClient) -> None:
    resp = test_client.post("/api/search", json={"query": "Нужен тихий отель с завтраком на двоих"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["needs_clarification"] is True
    assert data["clarification_message"] == "Пожалуйста, подскажите, в каком городе вы ищете отель?"
    assert data["hotels"] == []
    assert data["saved_to_history"] is False
    assert test_client.get("/api/history").json() == []


def test_city_colloquial_and_typo_correction(test_client: TestClient) -> None:
    resp_spb = test_client.post("/api/search", json={"query": "Хочу тихий отель в Питере с завтраком"})
    assert resp_spb.status_code == 200
    body_spb = resp_spb.json()
    assert body_spb["parsed_params"]["city"] == "Санкт-Петербург"
    assert body_spb["total_found"] > 0

    resp_typo = test_client.post("/api/search", json={"query": "Апартаменты в Перьми на 3 дня"})
    assert resp_typo.status_code == 200
    body_typo = resp_typo.json()
    assert body_typo["parsed_params"]["city"] == "Пермь"
    assert body_typo["total_found"] > 0


def test_relative_dates_and_vague_budget_and_no_reviews(test_client: TestClient) -> None:
    resp = test_client.post(
        "/api/search",
        json={"query": "Недорого отель в Перми на 3 дня"},
    )
    assert resp.status_code == 200
    data = resp.json()
    params = data["parsed_params"]
    today = date.today()
    assert params["check_in"] == today.isoformat()
    assert params["check_out"] == (today + timedelta(days=3)).isoformat()
    assert params["budget_mode"] == "budget"

    hotels = data["hotels"]
    assert len(hotels) >= 1
    scores = [h["match_score"] for h in hotels]
    assert scores == sorted(scores, reverse=True)

    resp_msk = test_client.post("/api/search", json={"query": "Апартаменты в Москве с видом на реку"})
    assert resp_msk.status_code == 200
    msk_hotels = resp_msk.json()["hotels"]
    no_rev = [h for h in msk_hotels if h["reviews_count"] == 0]
    assert len(no_rev) == 1
    assert no_rev[0]["review_summary"] is None


def test_review_summary_format_and_gemini_integration(test_client: TestClient, monkeypatch) -> None:
    resp = test_client.post("/api/search", json={"query": "Отель в Казани рядом с Кремлём и завтраком"})
    assert resp.status_code == 200
    hotels = resp.json()["hotels"]
    assert len(hotels) >= 1
    with_summary = [h for h in hotels if h["review_summary"] is not None]
    assert len(with_summary) >= 1
    summary = with_summary[0]["review_summary"]
    assert 2 <= len(summary["pros"]) <= 3
    assert 1 <= len(summary["cons"]) <= 2

    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    get_settings.cache_clear()
    try:
        fake_gemini_resp = MagicMock()
        fake_gemini_resp.status_code = 200
        fake_gemini_resp.raise_for_status = MagicMock()
        fake_gemini_resp.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "city": "Сочи",
                                        "city_raw": "Сочи",
                                        "check_in": "2026-12-10",
                                        "check_out": "2026-12-12",
                                        "guests": 2,
                                        "budget_max": 8000,
                                        "budget_mode": "exact",
                                        "property_type": "hotel",
                                        "wishes": ["бассейн / спа", "вид"],
                                    }
                                )
                            }
                        ]
                    }
                }
            ]
        }

        sync_client_mock = MagicMock()
        sync_client_mock.__enter__ = MagicMock(return_value=sync_client_mock)
        sync_client_mock.__exit__ = MagicMock(return_value=None)
        sync_client_mock.post = MagicMock(return_value=fake_gemini_resp)

        with patch("app.services.llm_service.httpx.Client", return_value=sync_client_mock):
            import asyncio

            llm = LLMService()
            parsed, mode = asyncio.run(llm.parse_search_query("Отель в Сочи с бассейном до 8000"))
            assert mode == "external_llm"
            assert parsed.city == "Сочи"
            assert parsed.budget_max == 8000
            assert "бассейн / спа" in parsed.wishes
            sync_client_mock.post.assert_called_once()
    finally:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        get_settings.cache_clear()


def test_hotel_detail_endpoint(test_client: TestClient) -> None:
    resp = test_client.get("/api/hotels/msk-1?match_score=95")
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["id"] == "msk-1"
    assert detail["match_score"] == 95
    assert detail["max_guests"] >= 2
    assert len(detail["gallery_urls"]) == 4
    assert len(detail["reviews"]) >= 1
    assert detail["review_summary"] is not None

    # Карточка без отзывов также открывается корректно
    no_rev = test_client.get("/api/hotels/msk-4")
    assert no_rev.status_code == 200
    assert no_rev.json()["reviews"] == []
    assert no_rev.json()["review_summary"] is None

    missing = test_client.get("/api/hotels/nonexistent-id")
    assert missing.status_code == 404


def test_fast_deferred_search_and_rich_catalog(test_client: TestClient) -> None:
    resp = test_client.post(
        "/api/search",
        json={"query": "Отель в Москве с завтраком", "defer_llm_reviews": True},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_found"] >= 6

    ids = [h["id"] for h in data["hotels"]]
    sum_resp = test_client.post("/api/hotels/summarize", json={"hotel_ids": ids})
    assert sum_resp.status_code == 200
    summaries = sum_resp.json()
    assert "msk-1" in summaries
    assert summaries["msk-4"] is None


def test_101hotels_html_parser() -> None:
    from app.services.provider_101hotels import _parse_city_html

    sample_html = """
    <div itemtype="https://schema.org/Hotel">
      <div class="slides" data-hotel-id="3913">
        <img itemprop="image" src="https://s.101hotelscdn.ru/uploads/image/hotel_image/3913/1.jpg" />
      </div>
      <div class="slides-img-js" data-url="https://s.101hotelscdn.ru/uploads/image/hotel_image/3913/2.jpg"></div>
      <a href="/main/cities/kazan/ramada.html" itemprop="url"><span itemprop="name">Отель Ramada Kazan</span></a>
      <span itemprop="streetAddress">Казань, ул. Чернышевского, 39</span>
      <span itemprop="ratingValue">9.6/10</span>
      <meta itemprop="reviewCount" content="2542" />
      <span data-price-value="20400">20 400</span>
      <span itemprop="amenityFeature"><meta itemprop="name" content="Wi-Fi" /></span>
    </div>
    <div itemtype="https://schema.org/Hotel">
      <div class="slides" data-hotel-id="9999">
        <img itemprop="image" src="https://s.101hotelscdn.ru/uploads/image/hotel_image/9999/1.jpg" />
      </div>
      <a href="/main/cities/kazan/fake.html" itemprop="url"><span itemprop="name">Отель Заглушка</span></a>
      <span itemprop="streetAddress">Казань, ул. Тестовая, 1</span>
      <span data-price-value="199998">199 998</span>
    </div>
    """
    items = _parse_city_html(sample_html, "Казань", limit=5, nights=2)
    assert len(items) == 1
    item = items[0]
    assert item.id == "101-3913"
    assert item.name == "Отель Ramada Kazan"
    assert item.address == "ул. Чернышевского, 39"
    assert item.price_per_night == 10200
    assert item.rating == 9.6
    assert item.rating_scale == 10
    assert item.reviews_total_reported == 2542
    assert len(item.gallery_urls) == 2
    assert "wi-fi" in item.amenities


def test_unique_per_hotel_review_summaries() -> None:
    from app.services.llm_service import _fallback_summarize_reviews

    s1 = _fallback_summarize_reviews([
        "Анна: + Панорамный вид на Неву и тёплые полы в ванной | − Крутая лестница без лифта",
        "Иван: + Уютная мини-кухня и кофемашина в номере, красивый вид | − Платная парковка во дворе",
        "Олег: + Отличная кухня и панорамный вид из окна | − Без лифта на 4 этаж",
    ])
    s2 = _fallback_summarize_reviews([
        "Ольга: + Тихий закрытый двор и быстрый интернет для работы | − Скудный выбор на завтраке",
        "Пётр: + Тихая спальня, удобный матрас и стабильный Wi-Fi | − Шумновато с улицы утром",
        "Мария: + Тихо, спокойная атмосфера, вкусный завтрак | − Слышимость из коридора",
    ])
    assert s1.pros != s2.pros
    assert s1.cons != s2.cons
    assert all("из 3" not in p for p in s1.pros)
    assert "Анна" not in " ".join(s1.pros)


def test_socks4_proxy_does_not_crash_endpoints(test_client: TestClient, monkeypatch) -> None:
    import app.services.llm_service as llms

    monkeypatch.setenv("ALL_PROXY", "socks4://127.0.0.1:10808")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "0.5")
    get_settings.cache_clear()
    llms._SHARED_HTTP_CLIENT_PROXY = None
    llms._SHARED_HTTP_CLIENT_DIRECT = None
    llms._GEMINI_COOLDOWN_UNTIL = 0.0

    try:
        # Не должно быть 500 Internal Server Error даже при socks4:// в системном окружении
        with patch.object(llms.LLMService, "_execute_gemini_attempts", return_value=None):
            det = test_client.get("/api/hotels/msk-1?match_score=90")
            assert det.status_code == 200
            sum_resp = test_client.post("/api/hotels/summarize", json={"hotel_ids": ["msk-1"]})
            assert sum_resp.status_code == 200
    finally:
        monkeypatch.delenv("ALL_PROXY", raising=False)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
        llms._SHARED_HTTP_CLIENT_PROXY = None
        llms._SHARED_HTTP_CLIENT_DIRECT = None
        llms._GEMINI_COOLDOWN_UNTIL = 0.0
        get_settings.cache_clear()
