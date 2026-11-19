"""Сопоставление карточек 2ГИС ↔ Яндекс (ADR §10). Чистая логика, тестируется без сети."""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from parser_maps.core.models import Organization
from parser_maps.hybrid.normalize import (
    domains_set,
    haversine_m,
    norm_address_tokens,
    norm_name,
    phones_set,
)

# Веса компонентов (пересчитываются по доступным полям).
_WEIGHTS = {"name": 0.35, "phone": 0.25, "site": 0.15, "address": 0.15, "distance": 0.10}


@dataclass
class MatchScore:
    score: float
    components: dict[str, float] = field(default_factory=dict)
    distance_m: float | None = None


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def score_pair(
    gis: Organization,
    yandex: Organization,
    *,
    country_code: str = "RU",
    max_distance_m: float = 100.0,
) -> MatchScore:
    """Оценка сходства двух карточек в [0..1]. Веса нормируются по доступным полям."""
    comps: dict[str, float] = {}
    weights: dict[str, float] = {}

    # Название — всегда есть
    comps["name"] = fuzz.token_set_ratio(norm_name(gis.name), norm_name(yandex.name)) / 100.0
    weights["name"] = _WEIGHTS["name"]

    # Телефоны
    gp, yp = phones_set(gis, country_code), phones_set(yandex, country_code)
    if gp and yp:
        comps["phone"] = 1.0 if gp & yp else 0.0
        weights["phone"] = _WEIGHTS["phone"]

    # Сайт (домен)
    gd, yd = domains_set(gis), domains_set(yandex)
    if gd and yd:
        comps["site"] = 1.0 if gd & yd else 0.0
        weights["site"] = _WEIGHTS["site"]

    # Адрес (токены улица+дом)
    ga, ya = norm_address_tokens(gis.address), norm_address_tokens(yandex.address)
    if ga and ya:
        comps["address"] = _jaccard(ga, ya)
        weights["address"] = _WEIGHTS["address"]

    # Расстояние
    distance = None
    if gis.lat is not None and gis.lon is not None and yandex.lat is not None and yandex.lon is not None:
        distance = haversine_m(gis.lat, gis.lon, yandex.lat, yandex.lon)
        comps["distance"] = max(0.0, 1.0 - distance / max_distance_m)
        weights["distance"] = _WEIGHTS["distance"]

    total_w = sum(weights.values())
    score = sum(comps[k] * weights[k] for k in weights) / total_w if total_w else 0.0
    return MatchScore(score=round(score, 4), components=comps, distance_m=distance)


@dataclass
class Pair:
    gis: Organization
    yandex: Organization
    match: MatchScore


def match_organizations(
    gis_orgs: list[Organization],
    yandex_orgs: list[Organization],
    *,
    country_code: str = "RU",
    threshold: float = 0.80,
    max_distance_m: float = 100.0,
) -> tuple[list[Pair], list[Organization], list[Organization]]:
    """Сопоставить два набора. Возвращает (пары, только_2ГИС, только_Яндекс).

    Блокинг по координатам: кандидаты только в пределах max_distance_m (если координаты есть
    у обеих карточек). Сетевые организации с общим телефоном без близости не склеиваются.
    Назначение один-к-одному, жадно по убыванию score.
    """
    candidates: list[tuple[float, int, int, MatchScore]] = []
    for i, g in enumerate(gis_orgs):
        for j, y in enumerate(yandex_orgs):
            # блокинг: если у обеих есть координаты и они далеко — пропускаем
            if g.lat is not None and g.lon is not None and y.lat is not None and y.lon is not None:
                if haversine_m(g.lat, g.lon, y.lat, y.lon) > max_distance_m:
                    continue
            ms = score_pair(g, y, country_code=country_code, max_distance_m=max_distance_m)
            if ms.score >= threshold:
                candidates.append((ms.score, i, j, ms))

    candidates.sort(key=lambda t: t[0], reverse=True)
    used_g: set[int] = set()
    used_y: set[int] = set()
    pairs: list[Pair] = []
    for _score, i, j, ms in candidates:
        if i in used_g or j in used_y:
            continue
        used_g.add(i)
        used_y.add(j)
        pairs.append(Pair(gis=gis_orgs[i], yandex=yandex_orgs[j], match=ms))

    only_gis = [g for i, g in enumerate(gis_orgs) if i not in used_g]
    only_yandex = [y for j, y in enumerate(yandex_orgs) if j not in used_y]
    return pairs, only_gis, only_yandex
