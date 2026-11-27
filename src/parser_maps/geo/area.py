"""Область поиска — полигон города или выбранных районов (OSM) — и проверка «точка внутри».

Геометрия хранится в WKB (shapely). Ядро и источники работают с Area, не зная про OSM.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from shapely import wkb
from shapely.geometry import Point, box
from shapely.geometry.base import BaseGeometry
from shapely.prepared import PreparedGeometry, prep

# Допуск у границы: организации на граничных улицах и неточность координат (~200 м).
EDGE_BUFFER_DEG = 0.002


@dataclass(frozen=True)
class Area:
    geom: BaseGeometry
    _prepared: PreparedGeometry
    _buffered: PreparedGeometry

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """(west, south, east, north)."""
        w, s, e, n = self.geom.bounds
        return float(w), float(s), float(e), float(n)

    def contains(self, lat: float, lon: float) -> bool:
        """Точка внутри области (с допуском у границы)."""
        return bool(self._buffered.contains(Point(lon, lat)))

    def intersects_box(self, west: float, south: float, east: float, north: float) -> bool:
        return bool(self._prepared.intersects(box(west, south, east, north)))


@lru_cache(maxsize=32)
def load_area(geom_wkb: bytes) -> Area:
    geom = wkb.loads(geom_wkb)
    return Area(geom, prep(geom), prep(geom.buffer(EDGE_BUFFER_DEG)))
