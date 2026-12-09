"""Сервис получения актуальных карточек отелей и апартаментов (адаптер Otello + локальный каталог)."""

import asyncio
from dataclasses import dataclass, field
from datetime import date
import logging
from typing import Literal

import httpx

from app.config import get_settings
from app.services.provider_101hotels import (
    LiveHotelItem,
    enrich_hotel_detail_sync,
    fetch_city_hotels_sync,
    fetch_reviews_parallel_sync,
    _HOTEL_INDEX,
)

logger = logging.getLogger(__name__)

# Набор проверенных фото интерьеров, номеров, завтраков и видов для ленивой галереи при открытии карточки
_HOTEL_GALLERY_POOL: tuple[str, ...] = (
    "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1582719478250-c89cae4dc85b?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1611892440504-42a792e24d32?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1551882547-ff40c63fe5fa?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1578683010236-d716f9a3f461?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1596394516093-501ba68a0ba6?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=1000&q=80",
)

_APARTMENT_GALLERY_POOL: tuple[str, ...] = (
    "https://images.unsplash.com/photo-1522708323590-d24dbb6b0267?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1502672260266-1c1ef2d93688?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1493809842364-78817add7ffb?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1560448204-e02f11c3d0e2?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1522771739844-6a9f6d5f14af?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1536376072261-38c75010e6c9?auto=format&fit=crop&w=1000&q=80",
    "https://images.unsplash.com/photo-1484154218962-a197022b5858?auto=format&fit=crop&w=1000&q=80",
)


@dataclass(slots=True)
class HotelRecord:
    """Сырая карточка объекта размещения из источника бронирования."""

    id: str
    name: str
    property_type: Literal["hotel", "apartment"]
    city: str
    address: str
    price_per_night: int
    rating: float
    available_rooms: int
    max_guests: int
    image_url: str
    description: str
    amenities: list[str] = field(default_factory=list)
    reviews: list[str] = field(default_factory=list)
    booking_url: str = "https://101hotels.com"
    gallery_urls: list[str] = field(default_factory=list)
    rating_scale: int = 5
    reviews_total_reported: int | None = None
    aspect_scores: dict[str, float] = field(default_factory=dict)
    source_provider: str = "seed"


def _live_to_record(item: LiveHotelItem) -> HotelRecord:
    return HotelRecord(
        id=item.id,
        name=item.name,
        property_type=item.property_type,
        city=item.city,
        address=item.address,
        price_per_night=item.price_per_night,
        rating=item.rating,
        available_rooms=item.available_rooms,
        max_guests=item.max_guests,
        image_url=item.image_url,
        description=item.description,
        amenities=item.amenities,
        reviews=item.reviews,
        booking_url=item.booking_url,
        gallery_urls=item.gallery_urls,
        rating_scale=item.rating_scale,
        reviews_total_reported=item.reviews_total_reported,
        aspect_scores=item.aspect_scores,
        source_provider="101hotels",
    )


def build_gallery_for_record(hotel: HotelRecord) -> list[str]:
    """Формирует набор из 4 фото для ленивой загрузки при открытии детальной карточки."""
    if hotel.gallery_urls:
        return hotel.gallery_urls

    pool = _APARTMENT_GALLERY_POOL if hotel.property_type == "apartment" else _HOTEL_GALLERY_POOL
    gallery: list[str] = [hotel.image_url]
    offset = sum(ord(ch) for ch in hotel.id) % len(pool)
    for idx in range(len(pool)):
        candidate = pool[(offset + idx) % len(pool)]
        if candidate not in gallery:
            gallery.append(candidate)
        if len(gallery) >= 4:
            break
    return gallery


_SEED_HOTELS: list[HotelRecord] = [
    # --- Москва (7) ---
    HotelRecord(
        id="msk-1",
        name="Бутик-отель Чистые Пруды",
        property_type="hotel",
        city="Москва",
        address="Чистопрудный бульвар, 12А",
        price_per_night=6200,
        rating=4.8,
        available_rooms=5,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=900&q=80",
        description="Уютный отель в историческом центре Москвы в 3 минутах от метро и парка.",
        amenities=["wi-fi", "завтрак", "тишина", "центр", "метро", "кондиционер"],
        reviews=[
            "Очень чистые номера, вкусные завтраки и вежливый персонал на стойке.",
            "Отличное расположение в самом центре, до метро три минуты, при этом во дворе тихо.",
            "Кровати удобные, стабильный Wi-Fi. Единственный минус — нет собственной парковки, сложнее с машиной.",
        ],
    ),
    HotelRecord(
        id="msk-2",
        name="Апарт-отель Сретенка Лофт",
        property_type="apartment",
        city="Москва",
        address="ул. Сретенка, 24/2",
        price_per_night=4300,
        rating=4.6,
        available_rooms=4,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1522708323590-d24dbb6b0267?auto=format&fit=crop&w=900&q=80",
        description="Светлые апартаменты с полностью оборудованной кухней недалеко от центра.",
        amenities=["wi-fi", "кухня", "центр", "метро", "кондиционер", "семейный"],
        reviews=[
            "Удобная оборудованная кухня, чисто и уютно, рядом три станции метро.",
            "Соотношение цены и качества супер. Но лифт старый и немного шумно со стороны улицы.",
        ],
    ),
    HotelRecord(
        id="msk-3",
        name="Гостиница Измайлово Гамма Эконом",
        property_type="hotel",
        city="Москва",
        address="Измайловское шоссе, 71 к4Г",
        price_per_night=3100,
        rating=4.3,
        available_rooms=14,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=900&q=80",
        description="Доступный городской отель рядом с метро Партизанская и Измайловским парком.",
        amenities=["wi-fi", "метро", "парковка", "завтрак"],
        reviews=[
            "Отличная цена для Москвы, метро прямо у входа, вкусный и сытный завтрак.",
            "Небольшая площадь номеров и бывают очереди на ресепшене вечером.",
        ],
    ),
    HotelRecord(
        id="msk-4",
        name="Апартаменты Сити Панорама (Новый объект)",
        property_type="apartment",
        city="Москва",
        address="Пресненская набережная, 8с1",
        price_per_night=11500,
        rating=4.9,
        available_rooms=2,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1502672260266-1c1ef2d93688?auto=format&fit=crop&w=900&q=80",
        description="Панорамные апартаменты в Москва-Сити с видом на реку и кухней.",
        amenities=["wi-fi", "вид", "кухня", "парковка", "кондиционер"],
        reviews=[],
    ),
    HotelRecord(
        id="msk-5",
        name="Отель Арбат Тихий Двор",
        property_type="hotel",
        city="Москва",
        address="Староконюшенный переулок, 19",
        price_per_night=5600,
        rating=4.7,
        available_rooms=6,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1611892440504-42a792e24d32?auto=format&fit=crop&w=900&q=80",
        description="Камерный отель в арбатских переулках вдали от шума магистралей.",
        amenities=["wi-fi", "завтрак", "тишина", "центр", "метро", "с животными"],
        reviews=[
            "Удивительно тихо для центра Москвы, приятный вежливый персонал и свежая выпечка на завтрак.",
            "Маленькая ванная комната в стандартных номерах, но всё очень чисто.",
        ],
    ),
    HotelRecord(
        id="msk-6",
        name="СПА-отель Замоскворечье Резиденс",
        property_type="hotel",
        city="Москва",
        address="ул. Пятницкая, 45",
        price_per_night=8900,
        rating=4.9,
        available_rooms=4,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1578683010236-d716f9a3f461?auto=format&fit=crop&w=900&q=80",
        description="Премиум-отель с крытым бассейном, СПА-зоной и бесплатной подземной парковкой.",
        amenities=["wi-fi", "бассейн / спа", "завтрак", "парковка", "центр", "кондиционер"],
        reviews=[
            "Роскошная СПА-зона с тёплым бассейном, подземная парковка и превосходные завтраки.",
            "Высокая стоимость проживания в выходные дни.",
        ],
    ),
    HotelRecord(
        id="msk-7",
        name="Студия Таганская Уют",
        property_type="apartment",
        city="Москва",
        address="ул. Верхняя Радищевская, 15",
        price_per_night=3700,
        rating=4.5,
        available_rooms=5,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1522771739844-6a9f6d5f14af?auto=format&fit=crop&w=900&q=80",
        description="Компактные бюджетные апартаменты у метро Таганская с кухней и быстрым Wi-Fi.",
        amenities=["wi-fi", "кухня", "метро", "тишина"],
        reviews=[
            "Очень удачная цена рядом с центром, в квартире тихо, быстрый Wi-Fi и чистая кухня.",
            "Нет собственной парковки во дворе, нужно искать место на улице.",
        ],
    ),

    # --- Санкт-Петербург (7) ---
    HotelRecord(
        id="spb-1",
        name="Отель Невский Дворик",
        property_type="hotel",
        city="Санкт-Петербург",
        address="Невский проспект, 88",
        price_per_night=5400,
        rating=4.8,
        available_rooms=7,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1582719478250-c89cae4dc85b?auto=format&fit=crop&w=900&q=80",
        description="Классический петербургский отель во внутреннем тихом дворе в центре города.",
        amenities=["wi-fi", "завтрак", "тишина", "центр", "метро"],
        reviews=[
            "Идеальное расположение в центре, тихий двор-колодец, очень чисто.",
            "Прекрасный персонал и домашние завтраки. Из минусов — слабая звукоизоляция двери в коридор.",
        ],
    ),
    HotelRecord(
        id="spb-2",
        name="Мини-отель На Фонтанке",
        property_type="hotel",
        city="Санкт-Петербург",
        address="наб. реки Фонтанки, 54",
        price_per_night=3500,
        rating=4.5,
        available_rooms=6,
        max_guests=2,
        image_url="https://images.unsplash.com/photo-1551882547-ff40c63fe5fa?auto=format&fit=crop&w=900&q=80",
        description="Недорогой уютный отель с видом на Фонтанку и быстрым выходом к метро.",
        amenities=["wi-fi", "вид", "центр", "метро", "тишина"],
        reviews=[
            "Очень выгодная цена и красивый вид на набережную, чистые комнаты.",
            "Отсутствует лифт, на четвёртый этаж с чемоданом тяжеловато, и нет своей парковки.",
        ],
    ),
    HotelRecord(
        id="spb-3",
        name="Апартаменты Петроградская Сказка",
        property_type="apartment",
        city="Санкт-Петербург",
        address="Каменноостровский проспект, 37",
        price_per_night=4200,
        rating=4.7,
        available_rooms=3,
        max_guests=5,
        image_url="https://images.unsplash.com/photo-1493809842364-78817add7ffb?auto=format&fit=crop&w=900&q=80",
        description="Просторные семейные апартаменты с кухней у метро Петроградская, можно с животными.",
        amenities=["wi-fi", "кухня", "метро", "семейный", "с животными"],
        reviews=[
            "Большая квартира с полноценной кухней, приняли с собакой без доплат!",
            "Удобные кровати, быстрый Wi-Fi. Местами заметен устаревший ремонт в подъезде.",
        ],
    ),
    HotelRecord(
        id="spb-4",
        name="Бутик-отель Мойки Берег",
        property_type="hotel",
        city="Санкт-Петербург",
        address="наб. реки Мойки, 62",
        price_per_night=6800,
        rating=4.9,
        available_rooms=4,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1596394516093-501ba68a0ba6?auto=format&fit=crop&w=900&q=80",
        description="Элегантный отель в двух шагах от Исаакиевской площади с панорамными завтраками.",
        amenities=["wi-fi", "завтрак", "вид", "центр", "тишина", "кондиционер"],
        reviews=[
            "Восхитительный вид на Мойку, свежие завтраки с шампанским, безупречная чистота.",
            "Ограниченное количество парковочных мест у входа.",
        ],
    ),
    HotelRecord(
        id="spb-5",
        name="Смарт-отель Лиговский Экспресс",
        property_type="hotel",
        city="Санкт-Петербург",
        address="Лиговский проспект, 63",
        price_per_night=2950,
        rating=4.4,
        available_rooms=11,
        max_guests=2,
        image_url="https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=900&q=80",
        description="Современный бюджетный отель в 4 минутах от Московского вокзала и метро.",
        amenities=["wi-fi", "метро", "завтрак", "кондиционер"],
        reviews=[
            "Отличное соотношение цены и качества, рядом вокзал и метро, вкусный кофе на завтрак.",
            "Компактные номера, если едете с большими чемоданами, будет тесновато.",
        ],
    ),
    HotelRecord(
        id="spb-6",
        name="Апарт-отель Васильевский Бриз",
        property_type="apartment",
        city="Санкт-Петербург",
        address="Средний проспект В.О., 48",
        price_per_night=3900,
        rating=4.6,
        available_rooms=6,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?auto=format&fit=crop&w=900&q=80",
        description="Светлые апартаменты с кухней, парковкой во дворе и тихими окнами.",
        amenities=["wi-fi", "кухня", "парковка", "тишина", "метро", "семейный"],
        reviews=[
            "Бесплатная парковка в закрытом дворе, тихая спальня и отличная кухня.",
            "До Невского проспекта две остановки на метро.",
        ],
    ),
    HotelRecord(
        id="spb-7",
        name="Отель Гранд Эрмитаж СПА",
        property_type="hotel",
        city="Санкт-Петербург",
        address="ул. Большая Морская, 28",
        price_per_night=9400,
        rating=4.9,
        available_rooms=3,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1578683010236-d716f9a3f461?auto=format&fit=crop&w=900&q=80",
        description="Отель премиум-класса со СПА-комплексом, хамамом и завтраками в центре.",
        amenities=["wi-fi", "бассейн / спа", "завтрак", "центр", "метро", "кондиционер"],
        reviews=[
            "Тёплый бассейн и хамам после долгих прогулок по Питеру — просто спасение!",
            "Высокая цена в период белых ночей и выходных.",
        ],
    ),

    # --- Сочи (6) ---
    HotelRecord(
        id="soc-1",
        name="Курортный отель Морской Бриз SPA",
        property_type="hotel",
        city="Сочи",
        address="Курортный проспект, 92",
        price_per_night=7800,
        rating=4.9,
        available_rooms=8,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1571003123894-1f0594d2b5d9?auto=format&fit=crop&w=900&q=80",
        description="Отель у моря с подогреваемым бассейном, СПА-комплексом и панорамным видом.",
        amenities=["wi-fi", "бассейн / спа", "вид", "завтрак", "кондиционер", "парковка"],
        reviews=[
            "Роскошный бассейн и СПА-зона, вид на море прямо с балкона, отличные завтраки.",
            "Высокая стоимость в сезон и ограниченная парковка у входа.",
        ],
    ),
    HotelRecord(
        id="soc-2",
        name="Гостевой отель Олимпийский Парк",
        property_type="hotel",
        city="Сочи",
        address="ул. Триумфальная, 14 (Адлер)",
        price_per_night=3400,
        rating=4.4,
        available_rooms=9,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1540541338287-41700207dee6?auto=format&fit=crop&w=900&q=80",
        description="Бюджетный отель в Адлере с бассейном во дворе, тихим районом и парковкой.",
        amenities=["wi-fi", "бассейн / спа", "парковка", "тишина", "кондиционер", "семейный"],
        reviews=[
            "Очень приятная цена, чистый бассейн, тихая улица и есть своя парковка.",
            "Неблизко до центра Сочи, зато до набережной Имеретинки 10 минут пешком.",
        ],
    ),
    HotelRecord(
        id="soc-3",
        name="Апартаменты Приморские Террасы",
        property_type="apartment",
        city="Сочи",
        address="ул. Приморская, 17",
        price_per_night=5200,
        rating=4.7,
        available_rooms=4,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1560448204-e02f11c3d0e2?auto=format&fit=crop&w=900&q=80",
        description="Апартаменты в центре Сочи у моря с кухней, кондиционером и видом на закат.",
        amenities=["wi-fi", "кухня", "вид", "центр", "кондиционер", "с животными"],
        reviews=[
            "Потрясающий вид на море, удобная кухня и кондиционер спасает в жару.",
            "Вечером бывает слышно музыку с набережной, если открыть балкон.",
        ],
    ),
    HotelRecord(
        id="soc-4",
        name="Отель Дендрарий Гарден",
        property_type="hotel",
        city="Сочи",
        address="ул. Яна Фабрициуса, 33",
        price_per_night=4500,
        rating=4.6,
        available_rooms=7,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=900&q=80",
        description="Зелёный тихий отель рядом с парком Дендрарий, завтраками и бассейном.",
        amenities=["wi-fi", "завтрак", "тишина", "бассейн / спа", "парковка", "кондиционер"],
        reviews=[
            "Утопает в зелени, очень тихо, вкусный завтрак и подогреваемый бассейн.",
            "К морю идти минут 12 под горку, обратно небольшой подъём.",
        ],
    ),
    HotelRecord(
        id="soc-5",
        name="Апарт-отель Марина Лагуна",
        property_type="apartment",
        city="Сочи",
        address="ул. Войкова, 21",
        price_per_night=4100,
        rating=4.5,
        available_rooms=5,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1522708323590-d24dbb6b0267?auto=format&fit=crop&w=900&q=80",
        description="Уютные апартаменты у Морского порта с кухней, кондиционером и видом.",
        amenities=["wi-fi", "кухня", "центр", "вид", "кондиционер"],
        reviews=[
            "До Морпорта 5 минут пешком, просторная кухня и хороший Wi-Fi.",
            "Небольшая парковка, лучше бронировать место заранее.",
        ],
    ),
    HotelRecord(
        id="soc-6",
        name="Вилла-отель Красная Поляна Эко",
        property_type="hotel",
        city="Сочи",
        address="ул. Эстонская, 81",
        price_per_night=6300,
        rating=4.8,
        available_rooms=6,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=900&q=80",
        description="Горный отель с сауной, видом на вершины, завтраками и парковкой.",
        amenities=["wi-fi", "бассейн / спа", "вид", "завтрак", "парковка", "тишина"],
        reviews=[
            "Невероятный горный воздух и вид из окна, отличная сауна и сытные завтраки.",
            "До моря около 40 минут на электричке, зато до канатки 5 минут.",
        ],
    ),

    # --- Казань (6) ---
    HotelRecord(
        id="kzn-1",
        name="Отель Булак Палас",
        property_type="hotel",
        city="Казань",
        address="ул. Право-Булачная, 43",
        price_per_night=4900,
        rating=4.8,
        available_rooms=6,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1564501049412-61c2a3083791?auto=format&fit=crop&w=900&q=80",
        description="Отель в 7 минутах пешком от Казанского Кремля с национальными завтраками.",
        amenities=["wi-fi", "завтрак", "центр", "парковка", "кондиционер"],
        reviews=[
            "Шикарные завтраки с эчпочмаками, до Кремля 7 минут, вежливый персонал.",
            "Маленькая парковка во дворе и слабый напор воды на верхнем этаже бывает вечером.",
        ],
    ),
    HotelRecord(
        id="kzn-2",
        name="Отель Баумана Лайт",
        property_type="hotel",
        city="Казань",
        address="ул. Профсоюзная, 22",
        price_per_night=2700,
        rating=4.4,
        available_rooms=10,
        max_guests=2,
        image_url="https://images.unsplash.com/photo-1618773928121-c32242e63f39?auto=format&fit=crop&w=900&q=80",
        description="Доступный компактный отель у пешеходной улицы Баумана и метро Кремлёвская.",
        amenities=["wi-fi", "центр", "метро"],
        reviews=[
            "Самый центр за небольшие деньги, чисто и аккуратно, быстрый Wi-Fi.",
            "Небольшие по площади номера и по выходным на улице бывает шумно.",
        ],
    ),
    HotelRecord(
        id="kzn-3",
        name="Апартаменты Казанка Ривер",
        property_type="apartment",
        city="Казань",
        address="ул. Сибгата Хакима, 51",
        price_per_night=4100,
        rating=4.7,
        available_rooms=4,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?auto=format&fit=crop&w=900&q=80",
        description="Тихие апартаменты с кухней и видом на реку Казанку и Чашу.",
        amenities=["wi-fi", "кухня", "вид", "тишина", "парковка", "семейный"],
        reviews=[
            "Тихо, красиво, есть всё для готовки на кухне и бесплатная парковка у дома.",
            "До центра нужно проехать одну станцию метро или 10 минут на такси.",
        ],
    ),
    HotelRecord(
        id="kzn-4",
        name="Отель Старо-Татарская Слобода",
        property_type="hotel",
        city="Казань",
        address="ул. Каюма Насыри, 18",
        price_per_night=5300,
        rating=4.9,
        available_rooms=5,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1582719478250-c89cae4dc85b?auto=format&fit=crop&w=900&q=80",
        description="Аутентичный отель у озера Кабан с тихим двориком, завтраками и парковкой.",
        amenities=["wi-fi", "завтрак", "тишина", "центр", "парковка", "вид"],
        reviews=[
            "Очень колоритное тихое место у набережной Кабана, вкусный завтрак и душевный приём.",
            "Бывают заняты номера с видом на озеро на ближайшие выходные.",
        ],
    ),
    HotelRecord(
        id="kzn-5",
        name="Отель Ривьера Аква СПА",
        property_type="hotel",
        city="Казань",
        address="пр. Фатыха Амирхана, 1Б",
        price_per_night=7400,
        rating=4.8,
        available_rooms=9,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1571003123894-1f0594d2b5d9?auto=format&fit=crop&w=900&q=80",
        description="Семейный курортный отель с бассейнами, СПА-зоной, завтраком и видом на Кремль.",
        amenities=["wi-fi", "бассейн / спа", "завтрак", "вид", "парковка", "семейный"],
        reviews=[
            "Дети в восторге от бассейна и аквазоны, шикарный вид на Кремль с верхних этажей.",
            "Много семей с детьми на завтраках в утренний час пик.",
        ],
    ),
    HotelRecord(
        id="kzn-6",
        name="Апартаменты Суконная Слобода",
        property_type="apartment",
        city="Казань",
        address="ул. Петербургская, 64",
        price_per_night=3200,
        rating=4.5,
        available_rooms=6,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1484154218962-a197022b5858?auto=format&fit=crop&w=900&q=80",
        description="Недорогие апартаменты в 2 минутах от метро с кухней и возможностью с питомцами.",
        amenities=["wi-fi", "кухня", "метро", "с животными", "семейный"],
        reviews=[
            "Отличная недорогая квартира прямо у метро, удобная кухня и приняли с собакой.",
            "Скромный вид во двор, зато очень спокойно ночью.",
        ],
    ),

    # --- Пермь (6) ---
    HotelRecord(
        id="prm-1",
        name="Отель Кама Центральный",
        property_type="hotel",
        city="Пермь",
        address="ул. Монастырская, 41",
        price_per_night=4600,
        rating=4.7,
        available_rooms=8,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=900&q=80",
        description="Деловой отель в историческом центре Перми рядом с набережной Камы.",
        amenities=["wi-fi", "завтрак", "центр", "вид", "парковка", "кондиционер"],
        reviews=[
            "Вид на Каму отличный, вкусный завтрак, чисто в номерах и быстрый Wi-Fi.",
            "Зимой у входа бывает скользко, а на парковке вечером мало свободных мест.",
        ],
    ),
    HotelRecord(
        id="prm-2",
        name="Апартаменты Компрос Уют",
        property_type="apartment",
        city="Пермь",
        address="Комсомольский проспект, 58",
        price_per_night=2900,
        rating=4.6,
        available_rooms=5,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1522771739844-6a9f6d5f14af?auto=format&fit=crop&w=900&q=80",
        description="Недорогие апартаменты в тихом квартале в центре Перми, можно с питомцами.",
        amenities=["wi-fi", "кухня", "тишина", "центр", "с животными"],
        reviews=[
            "Очень тихо, удобная кухня, разумная цена, заселили с котом без проблем.",
            "Нет лифта на 3 этаж и скромный напор горячей воды утром.",
        ],
    ),
    HotelRecord(
        id="prm-3",
        name="Гостиница Мотовилиха Парк",
        property_type="hotel",
        city="Пермь",
        address="ул. Уральская, 85",
        price_per_night=2500,
        rating=4.2,
        available_rooms=11,
        max_guests=2,
        image_url="https://images.unsplash.com/photo-1584132967334-10e028bd69f7?auto=format&fit=crop&w=900&q=80",
        description="Спокойный бюджетный отель с бесплатной парковкой и базовыми удобствами.",
        amenities=["wi-fi", "парковка", "тишина"],
        reviews=[],
    ),
    HotelRecord(
        id="prm-4",
        name="Отель Эспланада Премьер",
        property_type="hotel",
        city="Пермь",
        address="ул. Ленина, 58А",
        price_per_night=5900,
        rating=4.9,
        available_rooms=6,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=900&q=80",
        description="Флагманский отель в центре у Театра-Театра со СПА-зоной, завтраком и парковкой.",
        amenities=["wi-fi", "завтрак", "бассейн / спа", "центр", "парковка", "кондиционер"],
        reviews=[
            "Лучшие завтраки в городе, просторные номера с панорамными окнами и отличная СПА-зона.",
            "Дороже средних отелей по городу, но уровень полностью соответствует.",
        ],
    ),
    HotelRecord(
        id="prm-5",
        name="Апарт-отель Сибирская Галерея",
        property_type="apartment",
        city="Пермь",
        address="ул. Сибирская, 27",
        price_per_night=3500,
        rating=4.7,
        available_rooms=4,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1502672260266-1c1ef2d93688?auto=format&fit=crop&w=900&q=80",
        description="Стильные апартаменты в историческом центре с оборудованной кухней и видом.",
        amenities=["wi-fi", "кухня", "центр", "вид", "семейный"],
        reviews=[
            "Очень красиво оформленные апартаменты, рядом театр оперы и набережная, есть всё для готовки.",
            "Парковка вдоль улицы по вечерам бывает занята.",
        ],
    ),
    HotelRecord(
        id="prm-6",
        name="Отель Разгуляй Тихий Угол",
        property_type="hotel",
        city="Пермь",
        address="ул. Пушкина, 15",
        price_per_night=3200,
        rating=4.5,
        available_rooms=7,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1611892440504-42a792e24d32?auto=format&fit=crop&w=900&q=80",
        description="Уютный недорогой отель в шаговой доступности от набережной с завтраками.",
        amenities=["wi-fi", "завтрак", "тишина", "центр", "парковка"],
        reviews=[
            "Очень домашняя атмосфера, тихо, сытный завтрак и бесплатная парковка.",
            "Небольшой выбор каналов на ТВ, но интернет быстрый.",
        ],
    ),

    # --- Екатеринбург (6) ---
    HotelRecord(
        id="ekb-1",
        name="Отель Исеть Бизнес SPA",
        property_type="hotel",
        city="Екатеринбург",
        address="ул. Малышева, 74",
        price_per_night=5900,
        rating=4.8,
        available_rooms=7,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1568084680786-a84f91d1153c?auto=format&fit=crop&w=900&q=80",
        description="Современный отель в центре Екатеринбурга со СПА-зоной и завтраками.",
        amenities=["wi-fi", "завтрак", "бассейн / спа", "центр", "парковка", "кондиционер"],
        reviews=[
            "Отличная СПА-зона и сауна после прогулок, прекрасные завтраки и чистые номера.",
            "Дороговатый рум-сервис и бывает очередь на завтрак в 9 утра.",
        ],
    ),
    HotelRecord(
        id="ekb-2",
        name="Апартаменты Плотинка Студио",
        property_type="apartment",
        city="Екатеринбург",
        address="пр. Ленина, 38",
        price_per_night=3400,
        rating=4.5,
        available_rooms=4,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1536376072261-38c75010e6c9?auto=format&fit=crop&w=900&q=80",
        description="Уютные бюджетные апартаменты рядом с Плотинкой и метро Площадь 1905 года.",
        amenities=["wi-fi", "кухня", "центр", "метро"],
        reviews=[
            "Удобное расположение прямо у Плотинки, кухня полностью укомплектована.",
            "Небольшая слышимость из соседней квартиры и парковка только платная рядом.",
        ],
    ),
    HotelRecord(
        id="ekb-3",
        name="Бутик-отель Ельцин Парк",
        property_type="hotel",
        city="Екатеринбург",
        address="ул. Бориса Ельцина, 6",
        price_per_night=6700,
        rating=4.9,
        available_rooms=5,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1596394516093-501ba68a0ba6?auto=format&fit=crop&w=900&q=80",
        description="Дизайнерский отель на набережной Городского пруда с панорамным видом.",
        amenities=["wi-fi", "завтрак", "вид", "центр", "метро", "тишина"],
        reviews=[
            "Великолепный вид на пруд, очень стильные номера и тишина, до метро 5 минут.",
            "Платный подземный паркинг оплачивается отдельно.",
        ],
    ),
    HotelRecord(
        id="ekb-4",
        name="Отель Вайнера Эконом",
        property_type="hotel",
        city="Екатеринбург",
        address="ул. Вайнера, 19",
        price_per_night=2800,
        rating=4.3,
        available_rooms=9,
        max_guests=2,
        image_url="https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=900&q=80",
        description="Недорогой отель в центре города у пешеходной улицы и станции метро.",
        amenities=["wi-fi", "центр", "метро", "завтрак"],
        reviews=[
            "Лучшая цена в центре, чисто и удобно добираться до любой точки города.",
            "Вечером слышно пешеходную улицу, если открыть окно.",
        ],
    ),
    HotelRecord(
        id="ekb-5",
        name="Апарт-отель Тихий Урал",
        property_type="apartment",
        city="Екатеринбург",
        address="ул. Луначарского, 87",
        price_per_night=3900,
        rating=4.7,
        available_rooms=6,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1493809842364-78817add7ffb?auto=format&fit=crop&w=900&q=80",
        description="Просторные семейные апартаменты с кухней, парковкой и размещением с питомцами.",
        amenities=["wi-fi", "кухня", "парковка", "тишина", "семейный", "с животными"],
        reviews=[
            "Тихий двор, удобная кухня, своя парковка и без проблем заселили с котом.",
            "До метро пешком около 12 минут.",
        ],
    ),
    HotelRecord(
        id="ekb-6",
        name="Отель Высоцкий Панорама",
        property_type="hotel",
        city="Екатеринбург",
        address="ул. Малышева, 51",
        price_per_night=8200,
        rating=4.8,
        available_rooms=4,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1578683010236-d716f9a3f461?auto=format&fit=crop&w=900&q=80",
        description="Высотный отель с панорамным видом на город, СПА-комплексом и завтраками.",
        amenities=["wi-fi", "вид", "бассейн / спа", "завтрак", "центр", "кондиционер"],
        reviews=[
            "Фантастическая панорама Екатеринбурга с 38 этажа, хороший бассейн и завтрак.",
            "Лифты в часы пик приходится ждать около минуты.",
        ],
    ),

    # --- Калининград (6) ---
    HotelRecord(
        id="kgd-1",
        name="Отель Рыбная Деревня",
        property_type="hotel",
        city="Калининград",
        address="ул. Октябрьская, 6А",
        price_per_night=5600,
        rating=4.9,
        available_rooms=5,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1520250497591-112f2f40a3f4?auto=format&fit=crop&w=900&q=80",
        description="Отель в европейском стиле с видом на Кафедральный собор и реку Преголю.",
        amenities=["wi-fi", "завтрак", "вид", "центр", "тишина"],
        reviews=[
            "Волшебный вид на собор, чистейшие номера и вкусные завтраки с местной выпечкой.",
            "Сложно найти место для парковки в праздничные дни.",
        ],
    ),
    HotelRecord(
        id="kgd-2",
        name="Апарт-отель Амалиенау Гарден",
        property_type="apartment",
        city="Калининград",
        address="пр. Победы, 29",
        price_per_night=3600,
        rating=4.7,
        available_rooms=4,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1512918728675-ed5a9ecdebfd?auto=format&fit=crop&w=900&q=80",
        description="Тихие зелёные апартаменты в историческом районе вилл Амалиенау.",
        amenities=["wi-fi", "кухня", "тишина", "парковка", "семейный", "с животными"],
        reviews=[
            "Очень тихий зелёный район, просторная кухня и есть своя парковка во дворе.",
            "До центра 15 минут на трамвае, но прогулка приятная.",
        ],
    ),
    HotelRecord(
        id="kgd-3",
        name="Бутик-отель Кёнигсбергский Двор",
        property_type="hotel",
        city="Калининград",
        address="ул. Тельмана, 41",
        price_per_night=4800,
        rating=4.8,
        available_rooms=6,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1582719478250-c89cae4dc85b?auto=format&fit=crop&w=900&q=80",
        description="Особняк в районе Верхнего озера с тихим садом, завтраками и парковкой.",
        amenities=["wi-fi", "завтрак", "тишина", "парковка", "кондиционер"],
        reviews=[
            "Атмосфера старинного немецкого особняка, потрясающие завтраки и тихий сад.",
            "Нет лифта, так как здание историческое.",
        ],
    ),
    HotelRecord(
        id="kgd-4",
        name="Отель Площадь Победы Лайт",
        property_type="hotel",
        city="Калининград",
        address="Гвардейский проспект, 15",
        price_per_night=3100,
        rating=4.4,
        available_rooms=10,
        max_guests=2,
        image_url="https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=900&q=80",
        description="Доступный городской отель в самом центре рядом с вокзалом к морю.",
        amenities=["wi-fi", "центр", "завтрак"],
        reviews=[
            "Очень удобно ехать к морю в Зеленоградск и Светлогорск, хорошая цена и чистота.",
            "Небольшие номера без балкона.",
        ],
    ),
    HotelRecord(
        id="kgd-5",
        name="Апартаменты Остров Канта",
        property_type="apartment",
        city="Калининград",
        address="ул. Багратиона, 50",
        price_per_night=4200,
        rating=4.7,
        available_rooms=5,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?auto=format&fit=crop&w=900&q=80",
        description="Современные апартаменты с кухней в 5 минутах от острова Канта.",
        amenities=["wi-fi", "кухня", "центр", "вид", "семейный"],
        reviews=[
            "Отличная планировка, есть посудомойка и кофемашина, до Рыбной деревни 5 минут.",
            "Окна выходят на оживлённую улицу — при закрытых окнах тихо.",
        ],
    ),
    HotelRecord(
        id="kgd-6",
        name="СПА-отель Балтийская Волна",
        property_type="hotel",
        city="Калининград",
        address="Литовский вал, 23",
        price_per_night=7200,
        rating=4.9,
        available_rooms=4,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1571003123894-1f0594d2b5d9?auto=format&fit=crop&w=900&q=80",
        description="Отель с тёплым бассейном, янтарным СПА, завтраками и парковкой.",
        amenities=["wi-fi", "бассейн / спа", "завтрак", "парковка", "тишина", "кондиционер"],
        reviews=[
            "Превосходная СПА-зона с бассейном, очень вкусные завтраки и бесплатная парковка.",
            "До центральной площади около 20 минут пешком.",
        ],
    ),

    # --- Нижний Новгород (6) ---
    HotelRecord(
        id="goj-1",
        name="Отель Верхневолжская Набережная",
        property_type="hotel",
        city="Нижний Новгород",
        address="Верхне-Волжская набережная, 18",
        price_per_night=5100,
        rating=4.8,
        available_rooms=6,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1551882547-ff40c63fe5fa?auto=format&fit=crop&w=900&q=80",
        description="Отель с панорамным видом на Волгу в пешей доступности от Нижегородского Кремля.",
        amenities=["wi-fi", "завтрак", "вид", "центр", "тишина", "парковка"],
        reviews=[
            "Невероятные закаты над Волгой прямо из окна, очень чисто и вкусный завтрак.",
            "Небольшая площадь ванной комнаты, но всё аккуратно.",
        ],
    ),
    HotelRecord(
        id="goj-2",
        name="Апартаменты Покровка Лайф",
        property_type="apartment",
        city="Нижний Новгород",
        address="ул. Большая Покровская, 31",
        price_per_night=3300,
        rating=4.5,
        available_rooms=4,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1484154218962-a197022b5858?auto=format&fit=crop&w=900&q=80",
        description="Недорогие апартаменты с кухней прямо на главной пешеходной улице города.",
        amenities=["wi-fi", "кухня", "центр", "метро"],
        reviews=[
            "Выходишь сразу на Покровку, отличная цена и удобная кухня.",
            "Вечером в пятницу бывает шумновато с улицы.",
        ],
    ),
    HotelRecord(
        id="goj-3",
        name="Бутик-отель Рождественская Слобода",
        property_type="hotel",
        city="Нижний Новгород",
        address="ул. Рождественская, 28",
        price_per_night=4400,
        rating=4.7,
        available_rooms=7,
        max_guests=3,
        image_url="https://images.unsplash.com/photo-1564501049412-61c2a3083791?auto=format&fit=crop&w=900&q=80",
        description="Уютный отель в историческом здании у Стрелки с завтраками и тихим двором.",
        amenities=["wi-fi", "завтрак", "центр", "тишина", "кондиционер"],
        reviews=[
            "Шикарное расположение рядом с набережной и ресторанами, вкусные завтраки.",
            "Небольшая парковка во дворе.",
        ],
    ),
    HotelRecord(
        id="goj-4",
        name="СПА-отель Ока Премиум",
        property_type="hotel",
        city="Нижний Новгород",
        address="пр. Гагарина, 27",
        price_per_night=6500,
        rating=4.8,
        available_rooms=8,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1578683010236-d716f9a3f461?auto=format&fit=crop&w=900&q=80",
        description="Отель со СПА-центром, бассейном, видом на Оку и большой парковкой.",
        amenities=["wi-fi", "бассейн / спа", "завтрак", "парковка", "вид", "кондиционер"],
        reviews=[
            "Большой тёплый бассейн, прекрасные завтраки и всегда есть места на парковке.",
            "До Кремля нужно проехать 10 минут на транспорте.",
        ],
    ),
    HotelRecord(
        id="goj-5",
        name="Апартаменты Стрелка Вид",
        property_type="apartment",
        city="Нижний Новгород",
        address="ул. Совнаркомовская, 12",
        price_per_night=3800,
        rating=4.6,
        available_rooms=5,
        max_guests=4,
        image_url="https://images.unsplash.com/photo-1560448204-e02f11c3d0e2?auto=format&fit=crop&w=900&q=80",
        description="Апартаменты рядом с Нижегородской ярмаркой и метро, можно с питомцами.",
        amenities=["wi-fi", "кухня", "вид", "метро", "парковка", "с животными"],
        reviews=[
            "Вид на Стрелку и собор Александра Невского, просторная кухня, приняли с собакой.",
            "Рядом крупная развязка, при открытых окнах слышен транспорт.",
        ],
    ),
    HotelRecord(
        id="goj-6",
        name="Отель Минина Комфорт",
        property_type="hotel",
        city="Нижний Новгород",
        address="ул. Минина, 16",
        price_per_night=2950,
        rating=4.4,
        available_rooms=9,
        max_guests=2,
        image_url="https://images.unsplash.com/photo-1618773928121-c32242e63f39?auto=format&fit=crop&w=900&q=80",
        description="Недорогой спокойный отель в 5 минутах от Кремля и Чкаловской лестницы.",
        amenities=["wi-fi", "центр", "тишина"],
        reviews=[
            "Отличная цена прямо в центре, тихие номера и вежливый администратор.",
            "Завтрак не включён, но рядом много кафе.",
        ],
    ),
]


class BookingService:
    """Адаптер источника актуальных карточек отелей (101hotels / Otello / локальный каталог)."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def fetch_hotels_by_city(
        self,
        city: str,
        check_in: date | None = None,
        check_out: date | None = None,
        guests: int = 2,
    ) -> list[HotelRecord]:
        """Возвращает актуальные объекты размещения для выбранного города."""
        provider = self.settings.booking_provider.lower()
        if provider == "101hotels":
            live_items = await asyncio.to_thread(
                fetch_city_hotels_sync,
                city,
                check_in,
                check_out,
                guests,
                12,
                self.settings.booking_timeout_seconds,
            )
            if live_items:
                return [_live_to_record(item) for item in live_items]
            logger.info("Каталог 101hotels для %s недоступен, используется локальный каталог.", city)
        elif provider == "otello":
            remote = await self._try_fetch_otello(city)
            if remote:
                return remote
            logger.info("Otello API недоступно или вернуло пустой ответ, используется локальный каталог.")

        return [hotel for hotel in _SEED_HOTELS if hotel.city.lower() == city.lower()]

    async def get_hotel_by_id(self, hotel_id: str) -> HotelRecord | None:
        """Возвращает детальную карточку объекта размещения по его идентификатору."""
        if hotel_id.startswith("101-"):
            item = await asyncio.to_thread(
                enrich_hotel_detail_sync,
                hotel_id,
                self.settings.booking_timeout_seconds,
            )
            if item is not None:
                return _live_to_record(item)

        for hotel in _SEED_HOTELS:
            if hotel.id == hotel_id:
                return hotel

        if self.settings.booking_provider.lower() == "otello":
            return await self._try_fetch_otello_detail(hotel_id)
        return None

    async def get_hotels_by_ids(
        self,
        hotel_ids: list[str],
        load_reviews: bool = False,
    ) -> list[HotelRecord]:
        """Возвращает список объектов размещения по их ID (при необходимости подгружает живые отзывы)."""
        if load_reviews and self.settings.booking_provider.lower() == "101hotels":
            await asyncio.to_thread(
                fetch_reviews_parallel_sync,
                hotel_ids,
                self.settings.booking_timeout_seconds,
            )

        results: list[HotelRecord] = []
        seed_map = {h.id: h for h in _SEED_HOTELS}
        for hid in hotel_ids:
            if hid in _HOTEL_INDEX:
                results.append(_live_to_record(_HOTEL_INDEX[hid]))
            elif hid in seed_map:
                results.append(seed_map[hid])
        return results

    async def _try_fetch_otello_detail(self, hotel_id: str) -> HotelRecord | None:
        """Пытается загрузить детальную карточку конкретного отеля с внешнего API по HTTPS."""
        base_url = self.settings.booking_api_url.rstrip("/")
        if not base_url.startswith("https://"):
            return None

        headers = {"Accept": "application/json"}
        if self.settings.booking_api_key:
            headers["Authorization"] = f"Bearer {self.settings.booking_api_key}"

        try:
            async with httpx.AsyncClient(timeout=self.settings.booking_timeout_seconds) as client:
                resp = await client.get(f"{base_url}/api/hotels/{hotel_id}", headers=headers)
                if resp.status_code != 200 or "application/json" not in resp.headers.get("content-type", ""):
                    return None
                item = resp.json()
        except Exception as exc:
            logger.warning("Ошибка HTTPS-запроса карточки Otello (%s): %s", hotel_id, exc)
            return None

        if not isinstance(item, dict) or not item.get("name"):
            return None

        prop_type = "apartment" if item.get("property_type") == "apartment" else "hotel"
        return HotelRecord(
            id=str(item.get("id") or hotel_id),
            name=str(item["name"]),
            property_type=prop_type,
            city=str(item.get("city") or ""),
            address=str(item.get("address") or ""),
            price_per_night=max(500, int(item.get("price_per_night") or 4000)),
            rating=float(item.get("rating") or 4.5),
            available_rooms=max(1, int(item.get("available_rooms") or 1)),
            max_guests=max(1, int(item.get("max_guests") or 2)),
            image_url=str(
                item.get("image_url")
                or "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=900&q=80"
            ),
            description=str(item.get("description") or ""),
            amenities=[str(a).lower() for a in item.get("amenities", [])],
            reviews=[str(r) for r in item.get("reviews", []) if str(r).strip()],
            booking_url=str(item.get("booking_url") or base_url),
            gallery_urls=[str(g) for g in item.get("gallery_urls", []) if str(g).strip()],
        )

    async def _try_fetch_otello(self, city: str) -> list[HotelRecord]:
        """
        Пробует получить данные из внешнего сервиса бронирования по HTTPS.

        При блокировке/отсутствии JSON API корректно возвращает пустой список для fallback.
        """
        base_url = self.settings.booking_api_url.rstrip("/")
        if not base_url.startswith("https://"):
            return []

        headers = {"Accept": "application/json"}
        if self.settings.booking_api_key:
            headers["Authorization"] = f"Bearer {self.settings.booking_api_key}"

        try:
            async with httpx.AsyncClient(timeout=self.settings.booking_timeout_seconds) as client:
                resp = await client.get(f"{base_url}/api/search", params={"city": city}, headers=headers)
                if resp.status_code != 200 or "application/json" not in resp.headers.get("content-type", ""):
                    return []
                payload = resp.json()
        except Exception as exc:
            logger.warning("Ошибка HTTPS-запроса к Otello (%s): %s", base_url, exc)
            return []

        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return []

        records: list[HotelRecord] = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict) or not item.get("name"):
                continue
            prop_type = "apartment" if item.get("property_type") == "apartment" else "hotel"
            records.append(
                HotelRecord(
                    id=str(item.get("id") or f"otello-{idx}"),
                    name=str(item["name"]),
                    property_type=prop_type,
                    city=city,
                    address=str(item.get("address") or city),
                    price_per_night=max(500, int(item.get("price_per_night") or 4000)),
                    rating=float(item.get("rating") or 4.5),
                    available_rooms=max(1, int(item.get("available_rooms") or 1)),
                    max_guests=max(1, int(item.get("max_guests") or 2)),
                    image_url=str(
                        item.get("image_url")
                        or "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=900&q=80"
                    ),
                    description=str(item.get("description") or ""),
                    amenities=[str(a).lower() for a in item.get("amenities", [])],
                    reviews=[str(r) for r in item.get("reviews", []) if str(r).strip()],
                    booking_url=str(item.get("booking_url") or base_url),
                )
            )
        return records
