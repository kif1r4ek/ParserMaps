"""Привязка населённого пункта к «проекту» 2GIS и фильтр выдачи по пункту.

В 2GIS город в URL — это *проект* (2gis.ru/{slug}). Свой проект есть только у крупных городов;
посёлки и сёла входят в проект соседнего центра (Колывань → novosibirsk). Угаданный по имени слаг
несуществующего проекта 2GIS молча перенаправляет в произвольный город (kolyvan → minsk), поэтому
проект определяется по координатам: 2gis.{домен}/?m=lon,lat/13 перенаправляет на нужный проект.

Если пункт не совпадает с проектом, ищем «{ниша} {пункт}» внутри проекта и оставляем только
организации этого пункта (по административной привязке adm_div или близости к центру пункта).
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from loguru import logger

from parser_maps.app.resources import resource_dir

DOMAIN_BY_COUNTRY = {"RU": "ru", "KZ": "kz", "BY": "by"}

# Типы adm_div, обозначающие сам населённый пункт.
_SETTLEMENT_TYPES = {"city", "settlement", "living_area", "place"}
# Организация без подходящей adm_div принимается, если она ближе этого радиуса к центру пункта.
LOCALITY_RADIUS_KM = 3.0

_PROJECT_RE = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class TwoGisProject:
    domain: str  # ru | kz | by
    slug: str  # novosibirsk

    @property
    def base_url(self) -> str:
        return f"https://2gis.{self.domain}/{self.slug}"


@cache
def country_project_aliases(code: str) -> tuple[str, ...]:
    file = resource_dir() / "data" / "twogis_projects.json"
    return tuple(json.loads(file.read_text(encoding="utf-8"))[code])


def domain_for(country_code: str) -> str:
    return DOMAIN_BY_COUNTRY.get(country_code.upper(), "ru")


def coords_url(domain: str, lat: float, lon: float) -> str:
    """URL, который 2GIS перенаправляет на проект, покрывающий точку."""
    return f"https://2gis.{domain}/?m={lon:.5f}%2C{lat:.5f}%2F13"


def project_from_url(url: str) -> TwoGisProject | None:
    """Достать проект из итогового URL после перенаправления (https://2gis.ru/novosibirsk?m=…)."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not host.startswith("2gis."):
        return None
    domain = host.split(".", 1)[1]
    first = next((p for p in parts.path.split("/") if p), "")
    if not first or not _PROJECT_RE.match(first) or first in {"search", "firm", "geo"}:
        return None
    return TwoGisProject(domain, first)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("ё", "е")).strip()


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def _name_in(adm_name: str, locality: str) -> bool:
    """'рп. Колывань' содержит 'Колывань' как отдельное слово (а 'Колыванский район' — нет)."""
    pattern = rf"(^|[\s.\-«\"]){re.escape(locality)}($|[\s,»\"])"
    return re.search(pattern, _norm(adm_name)) is not None


def item_in_locality(
    item: dict[str, Any],
    *,
    name: str,
    lat: float | None,
    lon: float | None,
    radius_km: float = LOCALITY_RADIUS_KM,
) -> bool:
    """Относится ли элемент выдачи 2GIS к населённому пункту name."""
    loc = _norm(name)
    adm = [a for a in item.get("adm_div") or [] if isinstance(a, dict)]
    settlements = [a for a in adm if a.get("type") in _SETTLEMENT_TYPES and a.get("name")]
    if any(_name_in(a["name"], loc) for a in settlements):
        return True
    if settlements:
        return False  # явно привязан к другому пункту
    point = item.get("point") or {}
    if lat is None or lon is None or point.get("lat") is None or point.get("lon") is None:
        return False
    return _haversine_km(lat, lon, float(point["lat"]), float(point["lon"])) <= radius_km


class ProjectCache:
    """Кэш «координаты пункта → проект 2GIS» в JSON (чтобы не делать лишний переход каждый запуск)."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._data: dict[str, list[str]] = {}
        if path is not None and path.exists():
            try:
                self._data = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Не удалось прочитать кэш проектов 2GIS: {}", exc)

    @staticmethod
    def key(country_code: str, lat: float, lon: float) -> str:
        return f"{country_code.upper()}:{lat:.3f},{lon:.3f}"

    def get(self, key: str) -> TwoGisProject | None:
        v = self._data.get(key)
        return TwoGisProject(v[0], v[1]) if v and len(v) == 2 else None

    def set(self, key: str, project: TwoGisProject) -> None:
        self._data[key] = [project.domain, project.slug]
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить кэш проектов 2GIS: {}", exc)
