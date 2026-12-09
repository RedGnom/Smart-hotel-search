"""Адаптер реальных данных отелей и отзывов с 101hotels.com (на базе наработок команды)."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
import logging
import re
import time
from typing import Literal

from bs4 import BeautifulSoup, SoupStrainer
import httpx

logger = logging.getLogger(__name__)

_CITY_SLUGS: dict[str, str] = {
    "Москва": "moskva",
    "Санкт-Петербург": "sankt-peterburg",
    "Сочи": "sochi",
    "Казань": "kazan",
    "Пермь": "perm",
    "Екатеринбург": "ekaterinburg",
    "Калининград": "kaliningrad",
    "Нижний Новгород": "nizhniy_novgorod",
    "Новосибирск": "novosibirsk",
    "Краснодар": "krasnodar",
    "Самара": "samara",
    "Уфа": "ufa",
    "Ярославль": "yaroslavl",
    "Владивосток": "vladivostok",
}

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}

_AMENITY_NORMALIZATION: dict[str, str] = {
    "wi-fi": "wi-fi",
    "интернет": "wi-fi",
    "парковка": "парковка",
    "завтрак": "завтрак",
    "ресторан": "завтрак",
    "бассейн": "бассейн / спа",
    "спа": "бассейн / спа",
    "сауна": "бассейн / спа",
    "кондиционер": "кондиционер",
    "животн": "с животными",
    "кухн": "кухня",
}


@dataclass(slots=True)
class LiveHotelItem:
    """Промежуточное представление реального отеля, спарсенного с 101hotels.com."""

    id: str
    numeric_id: int
    name: str
    property_type: Literal["hotel", "apartment"]
    city: str
    address: str
    price_per_night: int
    rating: float
    rating_scale: int
    reviews_total_reported: int
    available_rooms: int
    max_guests: int
    image_url: str
    description: str
    amenities: list[str] = field(default_factory=list)
    reviews: list[str] = field(default_factory=list)
    aspect_scores: dict[str, float] = field(default_factory=dict)
    booking_url: str = "https://101hotels.com"
    detail_path: str = ""
    gallery_urls: list[str] = field(default_factory=list)
    detail_loaded: bool = False
    reviews_loaded: bool = False


_CITY_CACHE: dict[str, tuple[float, list[LiveHotelItem]]] = {}
_HOTEL_INDEX: dict[str, LiveHotelItem] = {}
_REVIEWS_CACHE: dict[int, tuple[float, list[str], dict[str, float]]] = {}
_CLIENT_DIRECT: httpx.Client | None = None
_CLIENT_PROXY: httpx.Client | None = None

_CITY_TTL_SEC = 1800.0
_REVIEWS_TTL_SEC = 86400.0
_HOTEL_STRAINER = SoupStrainer(attrs={"itemtype": lambda v: bool(v and "Hotel" in v)})


def _get_client(timeout: float = 6.0, direct: bool = True) -> httpx.Client:
    global _CLIENT_DIRECT, _CLIENT_PROXY
    timeout_cfg = httpx.Timeout(timeout, connect=3.0)
    if direct:
        if _CLIENT_DIRECT is None or _CLIENT_DIRECT.is_closed:
            _CLIENT_DIRECT = httpx.Client(
                timeout=timeout_cfg,
                follow_redirects=True,
                trust_env=False,
                limits=httpx.Limits(max_keepalive_connections=12, max_connections=24),
            )
        return _CLIENT_DIRECT
    if _CLIENT_PROXY is None or _CLIENT_PROXY.is_closed:
        _CLIENT_PROXY = httpx.Client(
            timeout=timeout_cfg,
            follow_redirects=True,
            trust_env=True,
            limits=httpx.Limits(max_keepalive_connections=12, max_connections=24),
        )
    return _CLIENT_PROXY


def _http_get_with_fallback(url: str, params: dict | None = None, timeout: float = 6.0) -> httpx.Response | None:
    """Сначала пробует прямое соединение (быстрее для 101hotels.com), при ошибке — системный прокси."""
    for use_direct in (True, False):
        try:
            resp = _get_client(timeout, direct=use_direct).get(url, params=params, headers=_BROWSER_HEADERS)
            if resp.status_code == 200:
                return resp
        except Exception:
            continue
    return None


def _http_post_with_fallback(url: str, data: dict, headers: dict, timeout: float = 6.0) -> httpx.Response | None:
    for use_direct in (True, False):
        try:
            resp = _get_client(timeout, direct=use_direct).post(url, data=data, headers=headers)
            if resp.status_code == 200:
                return resp
        except Exception:
            continue
    return None


def fetch_city_hotels_sync(
    city: str,
    check_in: date | None = None,
    check_out: date | None = None,
    guests: int = 2,
    limit: int = 12,
    timeout: float = 8.0,
) -> list[LiveHotelItem]:
    """Загружает и парсит реальные отели выбранного города с 101hotels.com."""
    slug = _CITY_SLUGS.get(city)
    if not slug:
        return []

    cache_key = f"{slug}:{check_in or ''}:{check_out or ''}:{guests}"
    now = time.monotonic()
    cached = _CITY_CACHE.get(cache_key)
    if cached and now - cached[0] < _CITY_TTL_SEC:
        return cached[1][:limit]

    params: dict[str, str | int] = {"adults": max(1, min(10, guests))}
    nights = 1
    if check_in and check_out:
        params["in"] = check_in.isoformat()
        params["out"] = check_out.isoformat()
        nights = max(1, (check_out - check_in).days)

    url = f"https://101hotels.com/main/cities/{slug}"
    resp = _http_get_with_fallback(url, params=params, timeout=timeout)
    if resp is None or len(resp.text) < 5000:
        logger.warning("Не удалось загрузить каталог 101hotels для %s", city)
        return []

    items = _parse_city_html(resp.text, city, limit=limit, nights=nights)
    if items:
        _CITY_CACHE[cache_key] = (now, items)
        for item in items:
            _HOTEL_INDEX[item.id] = item
    return items


def _parse_city_html(html: str, city: str, limit: int = 12, nights: int = 1) -> list[LiveHotelItem]:
    soup = BeautifulSoup(html, "html.parser", parse_only=_HOTEL_STRAINER)
    cards = soup.find_all(recursive=False) or soup.select("[itemtype*=Hotel]")
    parsed: list[LiveHotelItem] = []

    for card in cards:
        if len(parsed) >= limit:
            break
        id_el = card.select_one("[data-hotel-id]")
        name_el = card.select_one("[itemprop=name]")
        price_el = card.select_one("[data-price-value]")
        if not id_el or not name_el or not price_el:
            continue

        raw_id = id_el.get("data-hotel-id", "").strip()
        if not raw_id.isdigit():
            continue
        numeric_id = int(raw_id)

        name = re.sub(r"\s+", " ", name_el.get_text(" ", strip=True)).strip()
        if not name:
            continue

        try:
            raw_price = int(str(price_el.get("data-price-value", "0")).replace(" ", ""))
        except ValueError:
            raw_price = 0
        price = round(raw_price / max(1, nights))
        # Отсекаем некорректные/заглушечные цены агрегатора (например, 99 999 ₽/ночь)
        if price < 300 or price >= 85000:
            continue

        addr_el = card.select_one("[itemprop=streetAddress]")
        address = addr_el.get_text(" ", strip=True) if addr_el else city
        city_prefix = f"{city},"
        if address.lower().startswith(city_prefix.lower()):
            address = address[len(city_prefix):].strip()
        elif address.lower().startswith(city.lower() + " "):
            address = address[len(city):].strip(" ,")

        rating_el = card.select_one("[itemprop=ratingValue]")
        rating = 8.5
        if rating_el:
            m_rat = re.search(r"(\d+(?:\.\d+)?)", rating_el.get_text(" ", strip=True))
            if m_rat:
                rating = float(m_rat.group(1))

        rev_el = card.select_one("[itemprop=reviewCount]")
        reviews_total = 0
        if rev_el and rev_el.get("content", "").isdigit():
            reviews_total = int(rev_el["content"])

        link_el = card.select_one("a[itemprop=url]")
        detail_path = link_el.get("href", "").strip() if link_el else ""
        booking_url = f"https://101hotels.com{detail_path}" if detail_path.startswith("/") else "https://101hotels.com"

        img_el = card.select_one("img[itemprop=image]")
        main_img = (
            img_el.get("src") or img_el.get("data-src") or ""
            if img_el
            else ""
        )
        if not main_img:
            continue

        gallery = [main_img]
        for slide in card.select(".slides-img-js"):
            u = slide.get("data-url", "").strip()
            if u and u not in gallery:
                gallery.append(u)
            if len(gallery) >= 6:
                break

        amenities: list[str] = []
        for meta in card.select("[itemprop=amenityFeature] meta[itemprop=name]"):
            raw_a = meta.get("content", "").strip().lower()
            for stem, canonical in _AMENITY_NORMALIZATION.items():
                if stem in raw_a and canonical not in amenities:
                    amenities.append(canonical)
        for svc in card.select(".services .service"):
            raw_s = svc.get_text(" ", strip=True).lower()
            for stem, canonical in _AMENITY_NORMALIZATION.items():
                if stem in raw_s and canonical not in amenities:
                    amenities.append(canonical)

        distances = [d.get_text(" ", strip=True) for d in card.select(".distance-to")]
        dist_text = " · ".join(distances[:3])
        if any("метро" in d.lower() for d in distances) and "метро" not in amenities:
            amenities.append("метро")
        if any(re.search(r"до центра\s+(?:\d+\s*м|0\.\d|1\.\d\s*км)", d.lower()) for d in distances):
            if "центр" not in amenities:
                amenities.append("центр")

        lower_name = name.lower()
        prop_type: Literal["hotel", "apartment"] = (
            "apartment"
            if any(w in lower_name for w in ("апартамент", "апарт", "квартир", "студи", "лофт"))
            else "hotel"
        )
        if prop_type == "apartment" and "кухня" not in amenities:
            amenities.append("кухня")

        cancel_el = card.select_one(".payment-label")
        cancel_note = cancel_el.get_text(" ", strip=True) if cancel_el else ""
        description_parts = [p for p in (dist_text, cancel_note) if p]
        description = ". ".join(description_parts) if description_parts else f"Объект размещения в г. {city}."

        # Подтягиваем уже закешированные отзывы, если они были загружены ранее
        cached_revs = _REVIEWS_CACHE.get(numeric_id)
        reviews_list: list[str] = []
        aspect_scores: dict[str, float] = {}
        reviews_loaded = False
        if cached_revs and time.monotonic() - cached_revs[0] < _REVIEWS_TTL_SEC:
            reviews_list = cached_revs[1]
            aspect_scores = cached_revs[2]
            reviews_loaded = True

        parsed.append(
            LiveHotelItem(
                id=f"101-{numeric_id}",
                numeric_id=numeric_id,
                name=name,
                property_type=prop_type,
                city=city,
                address=address,
                price_per_night=price,
                rating=rating,
                rating_scale=10,
                reviews_total_reported=reviews_total,
                available_rooms=4,
                max_guests=4,
                image_url=main_img,
                description=description,
                amenities=amenities,
                reviews=reviews_list,
                aspect_scores=aspect_scores,
                booking_url=booking_url,
                detail_path=detail_path,
                gallery_urls=gallery,
                reviews_loaded=reviews_loaded,
            )
        )

    return parsed


def _parse_reviews_from_soup(soup: BeautifulSoup, limit: int = 12) -> tuple[list[str], dict[str, float]]:
    """Извлекает реальные отзывы конкретного отеля и аспектные оценки со страницы 101hotels."""
    reviews: list[str] = []
    for item_el in soup.select(".hotel-reviews__item"):
        if len(reviews) >= limit:
            break
        author_el = item_el.select_one(".hotel-reviews__item-client-name-inner")
        title_el = item_el.select_one(".hotel-reviews__item-title")
        text_el = item_el.select_one(".hotel-reviews__item-text")

        author = re.sub(r"\s+", " ", author_el.get_text(" ", strip=True)).strip() if author_el else "Гость"
        title = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True)).strip() if title_el else ""
        body = re.sub(r"\s+", " ", text_el.get_text(" ", strip=True)).strip() if text_el else ""

        if not body and not title:
            continue
        combined = f"{title}. {body}".strip(". ") if title and title.lower() not in body.lower() else (body or title)
        if len(combined) > 320:
            combined = combined[:317] + "..."
        reviews.append(f"{author}: {combined}")

    aspect_label_map = {
        "Расположение": "Расположение",
        "Обслуживание": "Сервис",
        "Цена/качество": "Цена/качество",
        "Чистота": "Чистота",
        "Питание": "Питание",
        "Качество сна": "Тишина",
    }
    aspect_scores: dict[str, float] = {}
    for bar in soup.select(".reviews-summary-bars .item"):
        name_el = bar.select_one(".name")
        score_el = bar.select_one(".score")
        if not name_el or not score_el:
            continue
        raw_name = name_el.get_text(" ", strip=True)
        label = aspect_label_map.get(raw_name, raw_name)
        try:
            aspect_scores[label] = round(float(score_el.get_text(strip=True)), 1)
        except ValueError:
            pass

    return reviews, aspect_scores


def _load_hotel_page_and_opinions_sync(
    item: LiveHotelItem,
    timeout: float = 6.0,
    with_opinions: bool = False,
) -> LiveHotelItem:
    """Загружает страницу конкретного отеля (реальные отзывы, описание, high-res галерею)."""
    detail_url = f"https://101hotels.com{item.detail_path}" if item.detail_path.startswith("/") else item.booking_url
    opinions_url = ""
    if with_opinions and item.detail_path.startswith("/main/cities/"):
        opinions_url = "https://101hotels.com" + item.detail_path.replace("/main/cities/", "/opinions/hotel/", 1)

    def _fetch(url: str) -> str | None:
        if not url:
            return None
        resp = _http_get_with_fallback(url, timeout=timeout)
        return resp.text if resp is not None else None

    if opinions_url:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_det = pool.submit(_fetch, detail_url)
            f_op = pool.submit(_fetch, opinions_url)
            det_html = f_det.result()
            op_html = f_op.result()
    else:
        det_html = _fetch(detail_url)
        op_html = None

    if det_html:
        soup = BeautifulSoup(det_html, "html.parser")
        desc_el = soup.select_one("[itemprop=description], .hotel-description, .description-text")
        if desc_el:
            desc_text = re.sub(r"\s+", " ", desc_el.get_text(" ", strip=True)).strip()
            desc_text = re.sub(r"^Про Гостиницу\s+Как добраться до Гостиницы\s+Описание\s*", "", desc_text)
            if desc_text:
                item.description = desc_text[:597] + "..." if len(desc_text) > 600 else desc_text

        hi_res: list[str] = []
        for el in soup.select(".hotel-gallery a, .fotorama a, [data-fancybox]"):
            src = (el.get("data-src") or el.get("href") or el.get("src") or "").strip()
            if src.startswith("https://") and src not in hi_res:
                hi_res.append(src)
            if len(hi_res) >= 8:
                break
        if hi_res:
            item.gallery_urls = hi_res
            item.image_url = hi_res[0]

        revs, _ = _parse_reviews_from_soup(soup)
        if revs:
            item.reviews = revs
            item.reviews_loaded = True
        item.detail_loaded = True

    if op_html:
        op_soup = BeautifulSoup(op_html, "html.parser")
        op_revs, op_aspects = _parse_reviews_from_soup(op_soup)
        if op_revs and len(op_revs) >= len(item.reviews):
            item.reviews = op_revs
        if op_aspects:
            item.aspect_scores = op_aspects
        item.reviews_loaded = True

    _REVIEWS_CACHE[item.numeric_id] = (time.monotonic(), item.reviews, item.aspect_scores)
    return item


def fetch_reviews_for_hotel_sync(
    numeric_id: int,
    limit: int = 12,
    timeout: float = 6.0,
) -> tuple[list[str], dict[str, float]]:
    """Загружает реальные отзывы конкретного отеля с его собственной страницы на 101hotels.com."""
    now = time.monotonic()
    cached = _REVIEWS_CACHE.get(numeric_id)
    if cached and now - cached[0] < _REVIEWS_TTL_SEC:
        return cached[1], cached[2]

    item = _HOTEL_INDEX.get(f"101-{numeric_id}")
    if item is None:
        return [], {}

    _load_hotel_page_and_opinions_sync(item, timeout=timeout, with_opinions=False)
    return item.reviews[:limit], item.aspect_scores


def fetch_reviews_parallel_sync(hotel_ids: list[str], timeout: float = 6.0) -> None:
    """Параллельно загружает реальные отзывы со страниц конкретных отелей 101hotels."""
    targets: list[LiveHotelItem] = []
    now = time.monotonic()
    for hid in hotel_ids:
        item = _HOTEL_INDEX.get(hid)
        if item is None:
            continue
        cached = _REVIEWS_CACHE.get(item.numeric_id)
        if cached and now - cached[0] < _REVIEWS_TTL_SEC:
            item.reviews = cached[1]
            item.aspect_scores = cached[2]
            item.reviews_loaded = True
            continue
        targets.append(item)

    if not targets:
        return

    with ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
        list(pool.map(lambda it: _load_hotel_page_and_opinions_sync(it, timeout=timeout, with_opinions=False), targets))


def enrich_hotel_detail_sync(hotel_id: str, timeout: float = 6.0) -> LiveHotelItem | None:
    """Подгружает полное описание, high-res галерею, реальные отзывы и аспектные оценки отеля."""
    item = _HOTEL_INDEX.get(hotel_id)
    if item is None:
        return None
    if item.detail_loaded and item.aspect_scores:
        return item
    return _load_hotel_page_and_opinions_sync(item, timeout=timeout, with_opinions=True)


def prewarm_top_cities_sync(cities: tuple[str, ...] = ("Москва", "Санкт-Петербург", "Казань", "Сочи", "Пермь")) -> None:
    """Фоновый прогрев кэша популярных городов при старте сервера."""
    with ThreadPoolExecutor(max_workers=len(cities)) as pool:
        list(pool.map(lambda c: fetch_city_hotels_sync(c, limit=12, timeout=6.0), cities))


def prefetch_hotel_details_sync(hotel_ids: list[str], timeout: float = 6.0) -> None:
    """Фоновая предзагрузка детальных карточек (фото + отзывы) для первых отелей выдачи."""
    targets = [hid for hid in hotel_ids[:3] if hid.startswith("101-") and hid in _HOTEL_INDEX]
    if not targets:
        return
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        list(pool.map(lambda hid: enrich_hotel_detail_sync(hid, timeout=timeout), targets))
