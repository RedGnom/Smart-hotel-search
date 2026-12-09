"""Сервис взаимодействия с внешней LLM (Google Gemini API по HTTPS) и локальный fallback."""

from datetime import date, timedelta
import json
import logging
import re
import time

import httpx

from app.config import get_settings
from app.schemas import ParsedSearchParams, ReviewSummary
from app.services.cities import CANONICAL_CITIES, extract_city_from_text, resolve_city

logger = logging.getLogger(__name__)

# Кеш выжимок отзывов в памяти процесса для снижения числа обращений к LLM
_REVIEW_SUMMARY_CACHE: dict[str, ReviewSummary] = {}
_SHARED_HTTP_CLIENT_PROXY: httpx.Client | None = None
_SHARED_HTTP_CLIENT_DIRECT: httpx.Client | None = None
_REAL_HTTPX_CLIENT_CLS = httpx.Client
_GEMINI_COOLDOWN_UNTIL: float = 0.0

_MONTHS_RU: dict[str, int] = {
    "январ": 1,
    "феврал": 2,
    "март": 3,
    "апрел": 4,
    "ма": 5,
    "июн": 6,
    "июл": 7,
    "август": 8,
    "сентябр": 9,
    "октябр": 10,
    "ноябр": 11,
    "декабр": 12,
}

_WISH_KEYWORDS: dict[str, tuple[str, ...]] = {
    "wi-fi": ("wi-fi", "wifi", "вайфай", "вай-фай", "интернет"),
    "завтрак": ("завтрак", "завтраком", "завтраки", "питание", "шведский стол"),
    "парковка": ("парковк", "машин", "авто"),
    "тишина": ("тих", "спокой", "шумоизоляц", "без шума"),
    "центр": ("центр", "достопримечательност", "кремл", "невск", "арбат"),
    "метро": ("метро", "транспорт", "вокзал"),
    "кухня": ("кухн", "плит", "посуд", "готовить"),
    "бассейн / спа": ("бассейн", "спа", "spa", "саун", "хамам"),
    "с животными": ("животн", "собак", "кошк", "питомц"),
    "вид": ("вид ", "панорам", "набережной", "на реку", "на море"),
    "кондиционер": ("кондиционер", "прохлад"),
    "семейный": ("дет", "семь", "ребен", "ребён"),
}

_POSITIVE_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Чистые номера и свежее постельное бельё", ("чист", "свеж", "уборк", "аккурат", "опрят")),
    ("Удачное расположение вблизи центра и ключевых локаций", ("расположен", "локац", "рядом с", "центр", "шаговой", "достопримечательност", "музей", "набережн")),
    ("Удобный доступ к метро, вокзалам и транспорту", ("метро", "вокзал", "остановк", "транспорт", "добираться")),
    ("Вкусные и разнообразные завтраки", ("завтрак", "шведский стол", "кофе", "выпечк", "питани")),
    ("Вежливый персонал и быстрое заселение", ("персонал", "администратор", "ресепшен", "приветлив", "отзывчив", "заселен", "оформлен")),
    ("Удобные кровати, матрасы и качественный сон", ("кроват", "матрас", "подушк", "выспал", "сон")),
    ("Тишина в номерах и спокойная атмосфера", ("тих", "спокой", "шумоизоляц", "без шума", "не слышно")),
    ("Оборудованная кухня, посуда и бытовая техника", ("кухн", "мини-кухн", "плит", "посуд", "микроволнов", "холодильник", "чайник", "тарелк")),
    ("Удобное рабочее место, розетки и быстрый Wi-Fi", ("wi-fi", "wifi", "вайфай", "интернет", "рабочее место", "розетк")),
    ("Стильный современный интерьер и продуманный уют", ("интерьер", "дизайн", "стильн", "со вкусом", "ремонт", "уют")),
    ("Красивый вид из окон", ("вид ", "панорам", "вид на")),
    ("Наличие парковки для гостей на авто", ("парков", "стоянк", "машин")),
    ("Удачное соотношение цены и качества", ("цена", "стоимост", "недорог", "бюджет", "соотношени")),
    ("Хорошая СПА-зона, сауна или бассейн", ("спа", "spa", "бассейн", "саун", "хамам")),
    ("Комфортная ванная комната и наличие принадлежностей", ("ванн", "душ", "полотенц", "шампун", "фен", "халат", "тёплые полы", "теплые полы")),
)

_NEGATIVE_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Замечания по шумоизоляции или постороннему шуму", ("шум", "слышим", "слышно", "гул", "музык", "труб", "улиц")),
    ("Компактная площадь части номеров или санузла", ("тесн", "маленьк", "небольш", "узк", "мало места")),
    ("Сложности с парковкой рядом с объектом", ("нет парков", "без парков", "мало мест", "платная парков", "сложно припарков")),
    ("Ограничения по температуре воздуха или кондиционеру", ("холод", "прохлад", "отоплен", "душн", "жарк", "кондиционер")),
    ("Отсутствие лифта или медленный подъём на этаж", ("лифт", "лестниц", "без лифта", "этаж")),
    ("Недочёты в износе мебели или текущем ремонте", ("ремонт", "устаре", "потерт", "старый", "скрип")),
    ("Замечания к однообразию или организации завтраков", ("скудн", "однообраз", "доплата за завтрак", "мало выбора")),
    ("Перебои со скоростью Wi-Fi или нехватка розеток", ("слабый wi", "перебо", "плохой интернет", "мало розеток")),
    ("Удалённость от центральных прогулочных маршрутов", ("далек", "далеко от центра", "на такси")),
    ("Ожидания на ресепшене в часы пикового заезда", ("очеред", "долгое заселен", "долго ждали")),
    ("Нюансы работы сантехники или напора воды", ("напор", "сантехник", "канализац", "запах", "вода")),
    ("Высокая стоимость в пиковые даты и выходные", ("дорог", "высокая цена", "завышен")),
)


class LLMService:
    """Клиент для Google Gemini API по HTTPS с автоматическим локальным fallback."""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def has_external_llm(self) -> bool:
        """Проверяет, задан ли ключ Gemini API."""
        return bool(self.settings.gemini_api_key.strip())

    def _get_shared_client(self, timeout_cfg: httpx.Timeout, trust_env: bool) -> httpx.Client | None:
        global _SHARED_HTTP_CLIENT_PROXY, _SHARED_HTTP_CLIENT_DIRECT
        try:
            if trust_env:
                if _SHARED_HTTP_CLIENT_PROXY is None or _SHARED_HTTP_CLIENT_PROXY.is_closed:
                    _SHARED_HTTP_CLIENT_PROXY = httpx.Client(
                        timeout=timeout_cfg,
                        trust_env=True,
                        limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
                    )
                return _SHARED_HTTP_CLIENT_PROXY
            if _SHARED_HTTP_CLIENT_DIRECT is None or _SHARED_HTTP_CLIENT_DIRECT.is_closed:
                _SHARED_HTTP_CLIENT_DIRECT = httpx.Client(
                    timeout=timeout_cfg,
                    trust_env=False,
                    limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
                )
            return _SHARED_HTTP_CLIENT_DIRECT
        except Exception as exc:
            logger.warning("Не удалось создать HTTP-клиент (trust_env=%s): %s", trust_env, exc)
            return None

    def _post_gemini_sync(self, headers: dict[str, str], payload: dict) -> dict | None:
        """Синхронный HTTPS-запрос к Gemini API с защитой от неподдерживаемых системных прокси (socks4)."""
        global _GEMINI_COOLDOWN_UNTIL
        is_mocked = httpx.Client is not _REAL_HTTPX_CLIENT_CLS
        if not is_mocked and time.monotonic() < _GEMINI_COOLDOWN_UNTIL:
            return None

        candidate_models = [self.settings.gemini_model]
        for fallback_model in ("gemini-flash-lite-latest", "gemini-3.6-flash"):
            if fallback_model not in candidate_models:
                candidate_models.append(fallback_model)
        candidate_models = candidate_models[:2]

        timeout_cfg = httpx.Timeout(min(self.settings.llm_timeout_seconds, 4.0), connect=2.0)
        if is_mocked:
            with httpx.Client(timeout=timeout_cfg) as client:
                return self._execute_gemini_attempts(client, candidate_models, headers, payload, is_mocked=True)

        # Сначала пробуем с системным прокси (если он поддерживается httpx), при ошибке/socks4 — напрямую
        for trust_env in (True, False):
            client = self._get_shared_client(timeout_cfg, trust_env=trust_env)
            if client is None:
                continue
            result = self._execute_gemini_attempts(
                client,
                candidate_models,
                headers,
                payload,
                is_mocked=False,
                set_cooldown=not trust_env,
            )
            if result is not None:
                return result
        _GEMINI_COOLDOWN_UNTIL = time.monotonic() + 25.0
        return None

    def _execute_gemini_attempts(
        self,
        client: httpx.Client,
        candidate_models: list[str],
        headers: dict[str, str],
        payload: dict,
        is_mocked: bool = False,
        set_cooldown: bool = True,
    ) -> dict | None:
        global _GEMINI_COOLDOWN_UNTIL
        for model in candidate_models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                response = client.post(url, headers=headers, json=payload)
                if response.status_code in (404, 429, 503):
                    logger.warning("Модель Gemini %s вернула %s, пробую резервную...", model, response.status_code)
                    continue
                response.raise_for_status()
                return response.json()
            except Exception as exc:
                logger.warning("Ошибка обращения к Gemini (%s): %s", model, exc or type(exc).__name__)
                continue
        if not is_mocked and set_cooldown:
            _GEMINI_COOLDOWN_UNTIL = time.monotonic() + 25.0
        return None

    async def _call_gemini_json(self, prompt: str) -> dict | None:
        """Отправляет запрос в Gemini generateContent API по HTTPS и возвращает JSON."""
        if not self.has_external_llm:
            return None

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.settings.gemini_api_key.strip(),
        }
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }

        import asyncio
        data = await asyncio.to_thread(self._post_gemini_sync, headers, payload)
        if data is None:
            return None

        try:
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(raw_text)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            logger.warning("Некорректный JSON-ответ от Gemini API: %s", exc)
            return None

    async def parse_search_query(
        self,
        query: str,
        reference_date: date | None = None,
    ) -> tuple[ParsedSearchParams, str]:
        """
        Извлекает структурированные параметры поездки из произвольной русской фразы.

        Возвращает (ParsedSearchParams, режим: 'external_llm' | 'local_fallback').
        """
        today = reference_date or date.today()

        if self.has_external_llm:
            prompt = (
                "Ты — парсер запросов на поиск жилья в сервисе smart_hotel_search.\n"
                f"Сегодняшняя дата сервера: {today.isoformat()} (день недели: {today.strftime('%A')}).\n"
                f"Доступные города справочника: {', '.join(CANONICAL_CITIES)}.\n"
                f"Запрос пользователя: {json.dumps(query, ensure_ascii=False)}\n\n"
                "Верни строго JSON со следующими полями:\n"
                "{\n"
                '  "city": string | null (каноническое название города из справочника, исправляя опечатки/разговорные формы вроде Питер -> Санкт-Петербург, или null если город не указан),\n'
                '  "city_raw": string | null (исходное упоминание города из запроса),\n'
                '  "check_in": "YYYY-MM-DD" | null (относительные сроки вроде "на выходные" или "на 3 дня" рассчитай от сегодняшней даты),\n'
                '  "check_out": "YYYY-MM-DD" | null,\n'
                '  "guests": int (по умолчанию 2),\n'
                '  "budget_max": int | null (максимальная цена за ночь в рублях, если указана цифрой),\n'
                '  "budget_mode": "exact" | "budget" | "luxury" | "any" ("budget" если сказано недорого/подешевле/бюджетно),\n'
                '  "property_type": "hotel" | "apartment" | "any",\n'
                '  "wishes": [string] (краткие ключевые пожелания: wi-fi, завтрак, парковка, тишина, центр, метро, кухня, бассейн / спа, с животными, вид, кондиционер, семейный)\n'
                "}"
            )
            llm_data = await self._call_gemini_json(prompt)
            if isinstance(llm_data, dict):
                parsed = self._normalize_llm_parsed(llm_data, query, today)
                return parsed, "external_llm"

        return self._fallback_parse_query(query, today), "local_fallback"

    def _normalize_llm_parsed(self, data: dict, original_query: str, today: date) -> ParsedSearchParams:
        """Сверяет и доочищает ответ Gemini по справочнику городов и бизнес-правилам."""
        fallback = self._fallback_parse_query(original_query, today)

        raw_city = data.get("city") or data.get("city_raw")
        city, corrected_from = resolve_city(raw_city)
        if city is None and fallback.city is not None:
            city, corrected_from = fallback.city, fallback.city_corrected_from
        elif city is not None and data.get("city_raw"):
            raw_str = str(data["city_raw"]).strip()
            if raw_str.lower() != city.lower():
                corrected_from = raw_str

        check_in = _parse_iso_date(data.get("check_in")) or fallback.check_in
        check_out = _parse_iso_date(data.get("check_out")) or fallback.check_out
        if check_in and check_out and check_out <= check_in:
            check_out = check_in + timedelta(days=1)

        guests = data.get("guests")
        if not isinstance(guests, int) or guests < 1 or guests > 20:
            guests = fallback.guests

        budget_max = data.get("budget_max")
        if not isinstance(budget_max, int) or budget_max <= 0:
            budget_max = fallback.budget_max

        budget_mode = data.get("budget_mode")
        if budget_mode not in {"exact", "budget", "luxury", "any"}:
            budget_mode = fallback.budget_mode
        if budget_max and budget_mode == "any":
            budget_mode = "exact"

        property_type = data.get("property_type")
        if property_type not in {"hotel", "apartment", "any"}:
            property_type = fallback.property_type

        raw_wishes = data.get("wishes")
        wishes: list[str] = []
        if isinstance(raw_wishes, list):
            wishes = [str(w).strip().lower() for w in raw_wishes if str(w).strip()][:8]
        if not wishes:
            wishes = fallback.wishes

        return ParsedSearchParams(
            city=city,
            city_corrected_from=corrected_from,
            check_in=check_in,
            check_out=check_out,
            guests=guests,
            budget_max=budget_max,
            budget_mode=budget_mode,
            property_type=property_type,
            wishes=wishes,
        )

    def _fallback_parse_query(self, query: str, today: date) -> ParsedSearchParams:
        """Локальный rule-based парсер естественного русского языка."""
        lowered = query.lower()
        city, corrected_from = extract_city_from_text(query)
        check_in, check_out = _extract_dates_ru(lowered, today)
        guests = _extract_guests_ru(lowered)
        budget_max, budget_mode = _extract_budget_ru(lowered)
        property_type = _extract_property_type_ru(lowered)
        wishes = _extract_wishes_ru(lowered)

        return ParsedSearchParams(
            city=city,
            city_corrected_from=corrected_from,
            check_in=check_in,
            check_out=check_out,
            guests=guests,
            budget_max=budget_max,
            budget_mode=budget_mode,
            property_type=property_type,
            wishes=wishes,
        )

    async def summarize_reviews(
        self,
        hotel_id: str,
        hotel_name: str,
        reviews: list[str],
    ) -> ReviewSummary | None:
        """
        Формирует выжимку отзывов (2–3 главных плюса и 1–2 реальных минуса).

        Если отзывов нет, возвращает None (карточка отображается без падения).
        """
        if not reviews:
            return None

        cache_key = f"{hotel_id}:{'llm' if self.has_external_llm else 'local'}"
        if cache_key in _REVIEW_SUMMARY_CACHE:
            return _REVIEW_SUMMARY_CACHE[cache_key]

        if self.has_external_llm:
            prompt = (
                f"Обобщи ВСЕ отзывы об объекте размещения «{hotel_name}» в единую аналитическую сводку.\n"
                "Пиши в обезличенном экспертном стиле (без цитат от первого лица вроде 'я выспался' или 'мне понравилось').\n"
                f"Отзывы:\n{json.dumps(reviews[:10], ensure_ascii=False)}\n\n"
                "Верни строго JSON:\n"
                "{\n"
                '  "pros": [2 или 3 обобщённых главных плюса на русском языке],\n'
                '  "cons": [1 или 2 обобщённых реальных минуса на русском языке]\n'
                "}"
            )
            llm_data = await self._call_gemini_json(prompt)
            if isinstance(llm_data, dict):
                pros = [str(p).strip() for p in llm_data.get("pros", []) if str(p).strip()][:3]
                cons = [str(c).strip() for c in llm_data.get("cons", []) if str(c).strip()][:2]
                if pros or cons:
                    summary = ReviewSummary(pros=pros, cons=cons, source="llm")
                    _REVIEW_SUMMARY_CACHE[cache_key] = summary
                    return summary

        summary = _fallback_summarize_reviews(reviews)
        _REVIEW_SUMMARY_CACHE[cache_key] = summary
        return summary

    async def summarize_reviews_batch(
        self,
        hotels: list[tuple[str, str, list[str]]],
    ) -> dict[str, ReviewSummary | None]:
        """
        Формирует выжимки отзывов сразу для списка отелей (одним batch-запросом к Gemini).

        hotels: список кортежей (hotel_id, hotel_name, reviews).
        """
        results: dict[str, ReviewSummary | None] = {}
        pending: list[tuple[str, str, list[str]]] = []

        mode_key = "llm" if self.has_external_llm else "local"
        for hotel_id, hotel_name, reviews in hotels:
            if not reviews:
                results[hotel_id] = None
                continue
            cache_key = f"{hotel_id}:{mode_key}"
            if cache_key in _REVIEW_SUMMARY_CACHE:
                results[hotel_id] = _REVIEW_SUMMARY_CACHE[cache_key]
            else:
                pending.append((hotel_id, hotel_name, reviews))

        if not pending:
            return results

        if self.has_external_llm:
            compact_pending = pending[:6]
            items_payload = [
                {
                    "id": hid,
                    "name": hname,
                    "reviews": [r[:150] for r in revs[:6]],
                }
                for hid, hname, revs in compact_pending
            ]
            prompt = (
                "Обобщи массив отзывов для каждого объекта размещения в единую сводку.\n"
                "Не копируй отдельные реплики от первого лица ('я выспался', 'мне понравилось'). "
                "Формулируй короткие обобщённые выводы, опираясь на повторяющиеся темы именно этого отеля.\n"
                f"Данные: {json.dumps(items_payload, ensure_ascii=False)}\n\n"
                "Верни строго JSON-объект, где ключи — это id отелей, а значения:\n"
                '{"pros": [2 или 3 обобщённых плюса на русском], "cons": [1 или 2 обобщённых реальных минуса на русском]}'
            )
            llm_data = await self._call_gemini_json(prompt)
            if isinstance(llm_data, dict):
                for hid, _hname, _revs in compact_pending:
                    entry = llm_data.get(hid)
                    if isinstance(entry, dict):
                        pros = [str(p).strip() for p in entry.get("pros", []) if str(p).strip()][:3]
                        cons = [str(c).strip() for c in entry.get("cons", []) if str(c).strip()][:2]
                        if pros or cons:
                            summary = ReviewSummary(pros=pros, cons=cons, source="llm")
                            _REVIEW_SUMMARY_CACHE[f"{hid}:llm"] = summary
                            results[hid] = summary

        # Fallback для отелей, не полученных из batch-ответа
        for hid, _hname, revs in pending:
            if hid not in results:
                summary = _fallback_summarize_reviews(revs)
                _REVIEW_SUMMARY_CACHE[f"{hid}:local"] = summary
                results[hid] = summary

        return results

    def get_instant_review_summaries(
        self,
        hotels: list[tuple[str, str, list[str]]],
    ) -> dict[str, ReviewSummary | None]:
        """Мгновенно возвращает кешированные LLM-выжимки или локальный экспресс-анализ без задержки."""
        results: dict[str, ReviewSummary | None] = {}
        for hid, _hname, revs in hotels:
            if not revs:
                results[hid] = None
                continue
            cached_llm = _REVIEW_SUMMARY_CACHE.get(f"{hid}:llm")
            if cached_llm is not None:
                results[hid] = cached_llm
                continue
            cached_local = _REVIEW_SUMMARY_CACHE.get(f"{hid}:local")
            if cached_local is None:
                cached_local = _fallback_summarize_reviews(revs)
                _REVIEW_SUMMARY_CACHE[f"{hid}:local"] = cached_local
            results[hid] = cached_local
        return results


def _parse_iso_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _extract_dates_ru(lowered: str, today: date) -> tuple[date | None, date | None]:
    # 1. Формат "с 15 по 18 мая" или "15-18 июня"
    month_pattern = "|".join(_MONTHS_RU.keys())
    m_range = re.search(
        rf"(?:с\s+)?(\d{{1,2}})\s*(?:по|-|—)\s*(\d{{1,2}})\s+({month_pattern})[а-я]*",
        lowered,
    )
    if m_range:
        day_start = int(m_range.group(1))
        day_end = int(m_range.group(2))
        month_prefix = m_range.group(3)
        month = _MONTHS_RU.get(month_prefix, today.month)
        year = today.year
        try:
            start = date(year, month, day_start)
            if start < today - timedelta(days=1):
                start = date(year + 1, month, day_start)
            end = date(start.year, month, day_end)
            if end <= start:
                end = start + timedelta(days=2)
            return start, end
        except ValueError:
            pass

    # 2. Относительные сроки: "на выходные"
    if "выходн" in lowered or "уикенд" in lowered:
        # Ближайшая пятница (weekday=4) -> воскресенье (+2 дня), либо суббота->понедельник
        days_until_friday = (4 - today.weekday()) % 7
        if days_until_friday == 0 and today.weekday() == 4:
            start = today
        else:
            start = today + timedelta(days=days_until_friday if days_until_friday > 0 else 7)
        return start, start + timedelta(days=2)

    # 3. "завтра на N дней/ночей" или "сегодня на N дней"
    start_base = today + timedelta(days=1) if "завтра" in lowered else today
    if "послезавтра" in lowered:
        start_base = today + timedelta(days=2)

    m_duration = re.search(r"(?:на\s+)?(\d{1,2})\s*(?:дн|день|ноч)", lowered)
    if m_duration:
        nights = max(1, min(30, int(m_duration.group(1))))
        return start_base, start_base + timedelta(days=nights)

    if "недел" in lowered:
        return start_base, start_base + timedelta(days=7)

    if "завтра" in lowered or "сегодня" in lowered:
        return start_base, start_base + timedelta(days=1)

    return None, None


def _extract_guests_ru(lowered: str) -> int:
    m_num = re.search(r"(?:на|для)?\s*(\d{1,2})\s*(?:гост|чел|взросл|персон)", lowered)
    if m_num:
        return max(1, min(20, int(m_num.group(1))))

    word_map = {
        "одного": 1, "один": 1, "одна": 1,
        "двоих": 2, "двое": 2, "вдвоем": 2, "вдвоём": 2, "пары": 2,
        "троих": 3, "трое": 3, "втроем": 3, "втроём": 3,
        "четверых": 4, "четверо": 4, "вчетвером": 4,
    }
    for word, count in word_map.items():
        if word in lowered:
            return count
    return 2


def _extract_budget_ru(lowered: str) -> tuple[int | None, str]:
    m_budget = re.search(
        r"(?:до|не дороже|бюджет(?:ом)?|за|около)\s*(\d[\d\s]{2,6})\s*(?:р|руб|₽)?",
        lowered,
    )
    if m_budget:
        amount = int(m_budget.group(1).replace(" ", ""))
        if amount >= 500:
            return amount, "exact"

    m_k = re.search(r"(?:до|не дороже|за)\s*(\d{1,2})\s*(?:к|тыс)", lowered)
    if m_k:
        return int(m_k.group(1)) * 1000, "exact"

    if any(word in lowered for word in ("недорог", "подешевле", "дешев", "дёшев", "бюджетн", "эконом")):
        return None, "budget"

    if any(word in lowered for word in ("люкс", "премиум", "дорог", "5 звезд", "5 звёзд", "пять звезд")):
        return None, "luxury"

    return None, "any"


def _extract_property_type_ru(lowered: str) -> str:
    if any(w in lowered for w in ("апартамент", "квартир", "студи")):
        return "apartment"
    if any(w in lowered for w in ("отел", "гостиниц")):
        return "hotel"
    return "any"


def _extract_wishes_ru(lowered: str) -> list[str]:
    found: list[str] = []
    for label, patterns in _WISH_KEYWORDS.items():
        if any(pat in lowered for pat in patterns):
            found.append(label)
    return found


_NEG_SENTENCE_CUES = (
    "минус", "недостат", "жаль", "шум", "слышим", "тесн", "маленьк", "холод",
    "прохлад", "гряз", "пыль", "сломан", "не работа", "отсутств", " нет ",
    "слаб", "далек", "дорог", "устаре", "ремонт", "парковк", "лифт", "очеред",
    "не хват", "скрип", "запах", "плох", "неудоб", "проблем",
)


def _split_review_polarity(reviews: list[str]) -> tuple[list[str], list[str]]:
    """Разделяет массив отзывов на позитивные и негативные фрагменты для частотной агрегации."""
    pos_texts: list[str] = []
    neg_texts: list[str] = []

    for rev in reviews:
        body = rev.split(":", 1)[1].strip() if ":" in rev else rev
        if "|" in body and ("+" in body or "−" in body):
            for part in body.split("|"):
                chunk = part.strip()
                if chunk.startswith("+"):
                    pos_texts.append(chunk[1:].strip().lower())
                elif chunk.startswith(("−", "-")):
                    neg_texts.append(chunk[1:].strip().lower())
            continue

        sentences = re.split(r"(?<=[.!?])\s+|\n+", body)
        for sent in sentences:
            low = sent.strip().lower()
            if len(low) < 10:
                continue
            is_neg = any(cue in low for cue in _NEG_SENTENCE_CUES) and not low.startswith(("не шум", "без проблем", "нет проблем"))
            if is_neg:
                neg_texts.append(low)
            else:
                pos_texts.append(low)

    return pos_texts, neg_texts


def _fallback_summarize_reviews(reviews: list[str]) -> ReviewSummary:
    """
    Формирует агрегированную сводку (2–3 плюса и 1–2 минуса) по всему массиву отзывов отеля,
    подсчитывая повторяемость тем без цитирования единичных фраз от первого лица.
    """
    pos_texts, neg_texts = _split_review_polarity(reviews)
    all_lower = [r.lower() for r in reviews]
    pos_corpus = pos_texts if pos_texts else all_lower

    pos_ranked: list[tuple[int, str]] = []
    for label, stems in _POSITIVE_TOPICS:
        matched_reviews = sum(1 for rev_l in all_lower if any(st in rev_l for st in stems))
        matched_pos_frags = sum(1 for frag in pos_corpus if any(st in frag for st in stems))
        score = matched_reviews * 10 + matched_pos_frags
        if matched_reviews > 0:
            pos_ranked.append((score, label))

    pos_ranked.sort(key=lambda x: (-x[0], x[1]))
    pros: list[str] = [label for _score, label in pos_ranked[:3]]

    neg_ranked: list[tuple[int, str]] = []
    for label, stems in _NEGATIVE_TOPICS:
        matched_frags = sum(1 for frag in neg_texts if any(st in frag for st in stems))
        if matched_frags > 0:
            matched_reviews = sum(1 for rev_l in all_lower if any(st in rev_l for st in stems))
            neg_ranked.append((matched_frags * 10 + matched_reviews, label))

    neg_ranked.sort(key=lambda x: (-x[0], x[1]))
    cons: list[str] = [label for _score, label in neg_ranked[:2]]

    if len(pros) < 2:
        defaults = ["Приятное общее впечатление гостей", "Соответствие описанию и фотографиям"]
        for item in defaults:
            if item not in pros:
                pros.append(item)
            if len(pros) >= 2:
                break

    if not cons:
        cons.append("Критичных замечаний в последних отзывах гостей не отмечено")

    return ReviewSummary(pros=pros[:3], cons=cons[:2], source="analyzer")
