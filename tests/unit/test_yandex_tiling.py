"""Геометрия квадратов поиска Яндекса (без сети)."""

from __future__ import annotations

import math

from parser_maps.sources.yandex.tiling import (
    MAX_Z,
    MIN_Z,
    BBox,
    Tile,
    cover,
    estimated_half_km,
    looks_dense,
    seed_bbox,
    split,
    tile_span_km,
)

MOSCOW = (55.7522, 37.6156)


def _covered(tiles: list[Tile], lat: float, lon: float, tol: float = 0.01) -> bool:
    """Точка внутри охвата хотя бы одного квадрата. tol — доля охвата: в Меркаторе квадрат севернее
    охватывает по широте чуть меньше (~0.05% на соседнем zoom) — это внутри запаса EFF_W/EFF_H."""
    for t in tiles:
        dlon, dlat = t.span_deg()
        if abs(lat - t.lat) <= dlat * (0.5 + tol) and abs(lon - t.lon) <= dlon * (0.5 + tol):
            return True
    return False


def test_bbox_around() -> None:
    b = BBox.around(*MOSCOW, 5.0)
    assert 9.9 < b.width_km < 10.1 and 9.9 < b.height_km < 10.1 and b.contains(*MOSCOW)


def test_seed_bbox_from_population() -> None:
    area = seed_bbox(55.307, 82.738, 0)  # село без данных о населении
    assert 3.9 < area.width_km < 4.1 and area.contains(55.307, 82.738)
    assert seed_bbox(*MOSCOW, 12_600_000).width_km > 70


def test_estimated_half_km_bounds() -> None:
    assert estimated_half_km(0) == 2.0
    assert 15 < estimated_half_km(1_600_000) < 30  # Новосибирск
    assert 2.0 <= estimated_half_km(10_807) < 3.0  # Колывань
    assert estimated_half_km(50_000_000) == 40.0


def test_cover_small_town_is_one_tile() -> None:
    tiles = cover(BBox.around(56.0, 60.0, 3.0))
    assert len(tiles) == 1 and tiles[0].z >= 12


def test_cover_big_city_is_grid_of_fine_tiles() -> None:
    area = seed_bbox(55.0302, 82.9204, 1_600_000)  # Новосибирск
    tiles = cover(area)
    assert all(t.z == MIN_Z for t in tiles) and 15 <= len(tiles) <= 60
    for lat in (area.south, area.north, (area.south + area.north) / 2):
        for lon in (area.west, area.east, (area.west + area.east) / 2):
            assert _covered(tiles, lat, lon)


def test_split_children_cover_parent() -> None:
    parent = Tile(*MOSCOW, 13)
    kids = split(parent)
    assert len(kids) == 4 and all(k.z == 14 for k in kids)
    dlon, dlat = parent.span_deg()
    for fy in (-0.5, -0.25, 0, 0.25, 0.5):
        for fx in (-0.5, -0.25, 0, 0.25, 0.5):
            assert _covered(kids, parent.lat + fy * dlat, parent.lon + fx * dlon)


def test_tile_span_halves_with_zoom() -> None:
    w13, h13 = tile_span_km(55.75, 13)
    w14, h14 = tile_span_km(55.75, 14)
    assert math.isclose(w13, 2 * w14) and math.isclose(h13, 2 * h14)


def _ring(lat: float, lon: float, r_km: float, n: int = 25) -> list[tuple[float, float]]:
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        rr = r_km * (i + 1) / n
        dlon = rr * math.cos(a) / (111.32 * math.cos(math.radians(lat)))
        pts.append((lat + rr * math.sin(a) / 111.32, lon + dlon))
    return pts


def test_looks_dense() -> None:
    tile = Tile(*MOSCOW, 13)  # ~11×9 км
    assert looks_dense(tile, _ring(*MOSCOW, 0.3))  # 25 кафе в радиусе 300 м → квадрат переполнен
    assert not looks_dense(tile, _ring(*MOSCOW, 6.0))  # редкие — обычная прокрутка
    assert not looks_dense(tile, _ring(*MOSCOW, 0.3, n=10))  # неполная страница — всё уже собрано
    assert not looks_dense(Tile(*MOSCOW, MAX_Z), _ring(*MOSCOW, 0.01))  # глубже делить нельзя
