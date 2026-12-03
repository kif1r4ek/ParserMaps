"""Гео-тайлинг выдачи Яндекс Карт (ADR-3) — чистая геометрия, без сети.

Замеры (2026-11-19, «кафе», Москва и Новосибирск):
* без ограничения области лента обрывается на ~700 организациях при заявленных 1800+;
* прокрутка выдачи с ?ll=…&z=13…15 ограничена видимой областью (z=14, центр Новосибирска:
  776 организаций, все в пределах ±2.4 × ±2.1 км), потолок одного запроса — порядка 800;
* если центр квадрата попадает в другой населённый пункт (пригородный посёлок), Яндекс ищет
  только в нём — поэтому квадраты мелкие (z ≥ 13), а не один на весь город;
* requestBounds в состоянии страницы — константа (~72×68 км), а не границы города: область пункта
  оцениваем по населению.

Пункт покрывается сеткой квадратов; квадрат, приблизившийся к потолку, делится на 4 со следующим
zoom. Плотность угадывается уже по первой странице (ближайшие к центру результаты): плотный центр
мегаполиса дробится сразу, без прокрутки до потолка.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import box

from parser_maps.browser.pool import VIEWPORT_H, VIEWPORT_W
from parser_maps.geo.area import Area

# Доля окна, по которой Яндекс реально ищет (часть карты закрыта панелью списка). Взято с запасом
# в меньшую сторону: недооценка даёт перекрытие соседних квадратов (дубли снимает дедупликация),
# переоценка дала бы пропуски между квадратами.
EFF_W = 0.70
EFF_H = 0.90
MIN_Z = 13  # крупнее нельзя: центр квадрата в пригородном посёлке «съедает» город в квадрате
MAX_SEED_Z = 15
COUNTRY_SEED_Z = 9
MAX_Z = 18
SPLIT_AT = 600  # столько организаций в квадрате = близко к потолку (~800) → делим
DENSE_FACTOR = 1.5  # оценка по первой странице > SPLIT_AT×DENSE_FACTOR → делим сразу
PAGE_SIZE = 25

_KM_PER_DEG_LAT = 111.32
_MIN_HALF_KM = 2.0  # минимальный «радиус» пункта (сёла с неизвестным населением)
_MAX_HALF_KM = 40.0
# Грубая плотность для оценки площади по населению. Малые города РФ рыхлые (Колывань, 10.8 тыс.:
# ~4×4 км), поэтому плотность занижена — лишняя площадь дешевле потерянных окраин.
_DENSITY_PER_KM2 = 1500.0


@dataclass(frozen=True)
class BBox:
    west: float
    south: float
    east: float
    north: float

    @classmethod
    def around(cls, lat: float, lon: float, half_km: float) -> BBox:
        dlat = half_km / _KM_PER_DEG_LAT
        dlon = half_km / (_KM_PER_DEG_LAT * max(0.1, math.cos(math.radians(lat))))
        return cls(lon - dlon, lat - dlat, lon + dlon, lat + dlat)

    @property
    def center(self) -> tuple[float, float]:  # (lat, lon)
        return (self.south + self.north) / 2, (self.west + self.east) / 2

    @property
    def width_km(self) -> float:
        return (self.east - self.west) * _KM_PER_DEG_LAT * math.cos(math.radians(self.center[0]))

    @property
    def height_km(self) -> float:
        return (self.north - self.south) * _KM_PER_DEG_LAT

    def contains(self, lat: float, lon: float) -> bool:
        return self.south <= lat <= self.north and self.west <= lon <= self.east

    def expand(self, fraction: float) -> BBox:
        dx = (self.east - self.west) * fraction / 2
        dy = (self.north - self.south) * fraction / 2
        return BBox(self.west - dx, self.south - dy, self.east + dx, self.north + dy)


@dataclass(frozen=True)
class Tile:
    lat: float
    lon: float
    z: int

    def span_deg(self) -> tuple[float, float]:
        """Эффективный размер области поиска (dlon, dlat) в градусах."""
        w_km, h_km = tile_span_km(self.lat, self.z)
        dlat = h_km / _KM_PER_DEG_LAT
        dlon = w_km / (_KM_PER_DEG_LAT * max(0.1, math.cos(math.radians(self.lat))))
        return dlon, dlat

    def area_km2(self) -> float:
        w, h = tile_span_km(self.lat, self.z)
        return w * h


def meters_per_px(lat: float, z: int) -> float:
    return 156543.03392 * math.cos(math.radians(lat)) / (2**z)


def tile_span_km(lat: float, z: int) -> tuple[float, float]:
    mpp = meters_per_px(lat, z)
    return VIEWPORT_W * EFF_W * mpp / 1000, VIEWPORT_H * EFF_H * mpp / 1000


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def estimated_half_km(population: int) -> float:
    """«Радиус» пункта по населению (площадь ≈ население / плотность), с запасом ×1.3."""
    if population <= 0:
        return _MIN_HALF_KM
    r = 1.3 * math.sqrt(population / (math.pi * _DENSITY_PER_KM2))
    return max(_MIN_HALF_KM, min(_MAX_HALF_KM, r))


def seed_bbox(lat: float, lon: float, population: int) -> BBox:
    """Область поиска пункта: квадрат вокруг центра со стороной по оценке площади из населения."""
    return BBox.around(lat, lon, estimated_half_km(population))


def cover(bbox: BBox) -> list[Tile]:
    """Покрыть область: один квадрат, если она влезает в zoom MIN_Z…MAX_SEED_Z, иначе сетка из MIN_Z."""
    lat, _ = bbox.center
    W, H = bbox.width_km, bbox.height_km
    z = MIN_Z
    for cand in range(MAX_SEED_Z, MIN_Z - 1, -1):
        w, h = tile_span_km(lat, cand)
        if w >= W and h >= H:
            z = cand
            break
    w, h = tile_span_km(lat, z)
    nx, ny = max(1, math.ceil(W / w)), max(1, math.ceil(H / h))
    tiles = []
    for iy in range(ny):
        for ix in range(nx):
            tiles.append(
                Tile(
                    lat=bbox.south + (iy + 0.5) * (bbox.north - bbox.south) / ny,
                    lon=bbox.west + (ix + 0.5) * (bbox.east - bbox.west) / nx,
                    z=z,
                )
            )
    return tiles


def tile_intersects(area: Area, tile: Tile) -> bool:
    dlon, dlat = tile.span_deg()
    return area.intersects_box(
        tile.lon - dlon / 2, tile.lat - dlat / 2, tile.lon + dlon / 2, tile.lat + dlat / 2
    )


def cover_country(area: Area) -> list[Tile]:
    """Сетка внутри границы страны, с отдельными частями по обе стороны 180°."""
    west, south, east, north = area.bounds
    partitions = [BBox(west, south, east, north)]
    if east - west > 180:
        partitions = [
            BBox(*area.geom.intersection(box(a, south, b, north)).bounds)
            for a, b in ((west, 0), (0, east))
        ]

    tiles = []
    for bounds in partitions:
        edge_lat = max(abs(bounds.south), abs(bounds.north))
        dlon, dlat = Tile(edge_lat, 0, COUNTRY_SEED_Z).span_deg()
        nx = max(1, math.ceil((bounds.east - bounds.west) / dlon))
        ny = max(1, math.ceil((bounds.north - bounds.south) / dlat))
        for iy in range(ny):
            lat = bounds.south + (iy + 0.5) * (bounds.north - bounds.south) / ny
            for ix in range(nx):
                lon = bounds.west + (ix + 0.5) * (bounds.east - bounds.west) / nx
                tile = Tile(lat, lon, COUNTRY_SEED_Z)
                if tile_intersects(area, tile):
                    tiles.append(tile)
    return tiles


def split(tile: Tile) -> list[Tile]:
    """4 дочерних квадрата следующего zoom, вместе покрывающих родителя."""
    dlon, dlat = tile.span_deg()
    z = tile.z + 1
    return [
        Tile(tile.lat + sy * dlat / 4, tile.lon + sx * dlon / 4, z)
        for sy in (1, -1)
        for sx in (-1, 1)
    ]


def looks_dense(tile: Tile, coords: list[tuple[float, float]]) -> bool:
    """По первой странице (ближайшие к центру результаты) оценить, упрётся ли квадрат в потолок.

    coords — (lat, lon) результатов первой страницы. Плотность ≈ k / (π r_k²), где r_k — расстояние
    до 90-го перцентиля. Ошибка в обе стороны безопасна: недооценка → обычная прокрутка с делением
    по факту, переоценка → лишнее деление (больше квадратов, но без потерь данных).
    """
    if len(coords) < PAGE_SIZE - 5 or tile.z >= MAX_Z:
        return False
    dists = sorted(haversine_km(tile.lat, tile.lon, la, lo) for la, lo in coords)
    k = max(1, int(len(dists) * 0.9))
    r = max(dists[k - 1], 0.02)
    expected = k / (math.pi * r * r) * tile.area_km2()
    return expected > SPLIT_AT * DENSE_FACTOR
