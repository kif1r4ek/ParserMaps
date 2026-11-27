"""Границы городов и районов из OpenStreetMap → таблицы city_area / district в data/geo.sqlite.

Данные © участники OpenStreetMap, лицензия ODbL 1.0 (https://www.openstreetmap.org/copyright).
Справочник — производная база данных: инструмент сборки открыт, атрибуция — в README и в UI.

Для пунктов справочника с населением ≥ MIN_POPULATION (после tools/build_geo.py):
1. Отношение OSM города — по GeoNames id через Wikidata (P1566 → P402), пакетно; если там нет —
   поиском Nominatim по названию. Отношение принимается, только если его полигон содержит центр пункта.
2. Кандидаты в районы — административные отношения внутри границы: один лёгкий запрос Overpass
   («только теги и рамки») на пачку городов.
3. Полигоны — Nominatim /lookup пачками по 50 (упрощены сервером). Районами считается самый крупный
   admin_level, который делит город на ≥ 2 частей и покрывает ≥ 60 % его площади.
Полигоны упрощаются до ~50 м и хранятся в WKB. Все ответы кэшируются в build/osm_cache — повторная или
прерванная сборка не ходит в сеть за уже полученным. Запросы — по правилам сервисов: свой User-Agent,
Nominatim не чаще 1 раза в секунду. Запуск (Windows Python):

    uv run python tools/build_osm_areas.py [--min-population 50000] [--only "Новосибирск"]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from shapely import wkb  # noqa: E402
from shapely.geometry import MultiPolygon, Point, Polygon, shape  # noqa: E402
from shapely.geometry.base import BaseGeometry  # noqa: E402
from shapely.ops import unary_union  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from parser_maps.geo.db import make_geo_engine  # noqa: E402
from parser_maps.geo.schema import CityArea, District, GeoBase, Locality  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
GEO_DB = ROOT / "data" / "geo.sqlite"
CACHE = ROOT / "build" / "osm_cache"

USER_AGENT = "parser-maps-geo-build/0.3 (one-off offline reference build)"
WIKIDATA = os.environ.get("PARSER_MAPS_WIKIDATA_URL", "https://query.wikidata.org/sparql")
NOMINATIM = os.environ.get("PARSER_MAPS_NOMINATIM_URL", "https://nominatim.openstreetmap.org").rstrip("/")
OVERPASS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
# Для периодических сборок (CI) — не больше 4 запросов в минуту.
NOMINATIM_PAUSE_S = max(1.1, float(os.environ.get("PARSER_MAPS_NOMINATIM_INTERVAL", "1.1")))
REQUEST_TIMEOUT_S = 45
CACHE_VERSION = 2
SIMPLIFY_DEG = 0.0005  # ~50 м
MIN_POPULATION = 50_000
CITY_CODES = ("PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLC")
MIN_DISTRICT_COVERAGE = 0.6
MIN_INSIDE_SHARE = 0.8  # доля площади района внутри города (соседи с общей границей отсекаются)
CENTER_TOLERANCE_DEG = 0.02  # центр пункта из GeoNames может быть чуть за границей (~2 км)
CITIES_PER_OVERPASS = 10
MAX_CANDIDATES_PER_LEVEL = 400
MAX_FAILED_BATCHES = 3

_PREFIXES = re.compile(
    r"^(городской округ|город|г\.|муниципальное образование|город республиканского значения|"
    r"город областного подчинения|город областного значения)\s+",
    re.IGNORECASE,
)


# --- сеть с кэшем ---
def _fetch(url: str, *, data: bytes | None = None, accept: str = "application/json") -> Any:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:  # noqa: S310
        return json.loads(resp.read())


def write_json(path: Path, value: Any) -> None:
    """Атомарная запись: прерывание процесса не оставляет повреждённый кэш."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
    temporary.replace(path)


def cached(key: str, fetch: Any, *, attempts: int = 3) -> Any:
    """Ответ из build/osm_cache или сеть с повторами (fetch(attempt) → JSON)."""
    path = CACHE / f"{key}.json"
    if path.exists():
        try:
            return json.loads(path.read_text("utf-8"))
        except json.JSONDecodeError:
            print(f"    повреждён кэш {key}, загружаю заново")
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            result = fetch(attempt)
            write_json(path, result)
            return result
        except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError) as e:
            last = e
            if isinstance(e, urllib.error.HTTPError) and e.code in (403, 429):
                break  # сервис ограничил доступ; повторить сборку можно позже
            if attempt == attempts - 1:
                break
            wait = 30 * (attempt + 1) if "429" in str(e) else 5 * (attempt + 1)
            print(f"    повтор {key}: {e}; жду {wait} с")
            time.sleep(wait)
    raise RuntimeError(f"сервис недоступен ({key}): {last}")


def _digest(items: list[Any]) -> str:
    return hashlib.sha1(",".join(map(str, items)).encode()).hexdigest()[:12]


def wikidata_relations(geonames_ids: list[int]) -> dict[int, list[int]]:
    """GeoNames id → id отношений OSM (Wikidata P1566 → P402)."""
    out: dict[int, list[int]] = defaultdict(list)
    for i in range(0, len(geonames_ids), 150):
        chunk = geonames_ids[i : i + 150]
        values = " ".join(f'"{g}"' for g in chunk)
        query = f"SELECT ?gn ?osm WHERE {{ VALUES ?gn {{ {values} }} ?c wdt:P1566 ?gn; wdt:P402 ?osm . }}"
        url = WIKIDATA + "?" + urllib.parse.urlencode({"query": query, "format": "json"})
        data = cached(f"wd_{_digest(chunk)}", lambda _a, u=url: _fetch(u))
        for b in data["results"]["bindings"]:
            osm = b["osm"]["value"]
            if osm.isdigit():
                out[int(b["gn"]["value"])].append(int(osm))
    return out


def nominatim_search(loc: Locality) -> list[int]:
    """Запасной путь: отношения administrative с названием пункта поблизости от центра."""
    params = {
        "q": loc.name,
        "countrycodes": loc.country_code.lower(),
        "format": "jsonv2",
        "limit": "10",
        "viewbox": f"{loc.lon - 0.5},{loc.lat + 0.5},{loc.lon + 0.5},{loc.lat - 0.5}",
        "bounded": "1",
        "polygon_geojson": "1",
        "polygon_threshold": str(SIMPLIFY_DEG),
        "extratags": "1",
    }
    url = f"{NOMINATIM}/search?" + urllib.parse.urlencode(params)

    def fetch(_a: int) -> Any:
        time.sleep(NOMINATIM_PAUSE_S)
        return _fetch(url)

    found = cached(f"ns_{loc.id}", fetch)
    targets = {norm(loc.name), norm(loc.name_ascii)}
    candidates = [
        e
        for e in found
        if e.get("osm_type") == "relation"
        and e.get("type") in {"administrative", "city", "town", "village"}
        # Nominatim может вернуть русское название для английского GeoNames (Stavropol’).
        # Для place=city/town/village совпадение перевода не обязательно: далее проверяется полигон.
        and (e.get("type") != "administrative" or norm(e.get("name", "")) in targets)
    ]
    # Поиск может вернуть полигон сразу: отдельный /lookup тогда не нужен.
    # Старый кэш без geojson остаётся совместимым и догружается через lookup().
    for entry in candidates:
        if entry.get("geojson"):
            osm_id = int(entry["osm_id"])
            _geoms[osm_id] = _boundary(entry)
            write_json(CACHE / "geom" / f"R{osm_id}.json", entry)
    return [int(e["osm_id"]) for e in candidates]


@dataclass
class Boundary:
    id: int
    name: str
    admin_level: int
    geom: BaseGeometry | None


_geoms: dict[int, Boundary | None] = {}


def lookup(ids: list[int]) -> dict[int, Boundary]:
    """Полигоны отношений через Nominatim /lookup (пачки по 50, кэш по каждому id)."""
    todo = [i for i in dict.fromkeys(ids) if i not in _geoms]
    for i in list(todo):
        path = CACHE / "geom" / f"R{i}.json"
        if path.exists():
            try:
                _geoms[i] = _boundary(json.loads(path.read_text("utf-8")))
                todo.remove(i)
            except json.JSONDecodeError:
                pass
    for k in range(0, len(todo), 50):
        chunk = todo[k : k + 50]
        params = {
            "osm_ids": ",".join(f"R{i}" for i in chunk),
            "format": "jsonv2",
            "polygon_geojson": "1",
            "polygon_threshold": str(SIMPLIFY_DEG),
            "extratags": "1",
        }
        url = f"{NOMINATIM}/lookup?" + urllib.parse.urlencode(params)

        def fetch(_a: int, u: str = url) -> Any:
            time.sleep(NOMINATIM_PAUSE_S)
            return _fetch(u)

        got = {int(e["osm_id"]): e for e in cached(f"lookup_{_digest(chunk)}", fetch)}
        for i in chunk:
            e = got.get(i, {"osm_id": i, "missing": True})
            path = CACHE / "geom" / f"R{i}.json"
            write_json(path, e)
            _geoms[i] = _boundary(e)
    return {i: b for i in ids if (b := _geoms.get(i)) is not None}


def _boundary(e: dict[str, Any]) -> Boundary | None:
    if e.get("missing") or not e.get("geojson"):
        return None
    try:
        geom = shape(e["geojson"])
    except (ValueError, TypeError, KeyError):
        return None
    if not geom.is_valid:
        geom = geom.buffer(0)
    if not isinstance(geom, (Polygon, MultiPolygon)) or geom.is_empty:
        geom = None
    level = (e.get("extratags") or {}).get("admin_level") or "0"
    return Boundary(int(e["osm_id"]), e.get("name") or "", int(level) if level.isdigit() else 0, geom)


@dataclass
class Candidate:
    id: int
    name: str
    admin_level: int
    bbox: tuple[float, float, float, float]  # minlat, minlon, maxlat, maxlon


@dataclass
class City:
    loc: Locality
    boundary: Boundary
    candidates: list[Candidate] = field(default_factory=list)


def overpass_children(cities: list[City]) -> None:
    """Административные отношения внутри границ пачки городов — только теги и рамки (дёшево)."""
    ids = sorted(c.boundary.id for c in cities)
    query = (
        f"[out:json][timeout:35];rel(id:{','.join(map(str, ids))});map_to_area->.c;"
        f'rel(area.c)[boundary=administrative][admin_level~"^(5|6|7|8|9|10)$"];out tags bb;'
    )
    data = urllib.parse.urlencode({"data": query}).encode()

    def fetch(attempt: int) -> Any:
        endpoint = OVERPASS[attempt % len(OVERPASS)]
        result = _fetch(endpoint, data=data)
        if "runtime error" in str(result.get("remark", "")):
            raise RuntimeError(result["remark"])
        # Продолжать через ответившее зеркало, не тратя таймауты на недоступные в каждой пачке.
        OVERPASS.remove(endpoint)
        OVERPASS.insert(0, endpoint)
        time.sleep(2)
        return result

    elements = cached(f"children_{_digest(ids)}", fetch)["elements"]
    for city in cities:
        w, s, e, n = city.boundary.geom.bounds  # type: ignore[union-attr]
        for el in elements:
            tags, b = el.get("tags", {}), el.get("bounds")
            name = tags.get("name:ru") or tags.get("name")
            raw_level = str(tags.get("admin_level", "0"))
            level = int(raw_level) if raw_level.isdigit() else 0
            if not b or not name or level <= city.boundary.admin_level or el["id"] == city.boundary.id:
                continue
            clat, clon = (b["minlat"] + b["maxlat"]) / 2, (b["minlon"] + b["maxlon"]) / 2
            if s <= clat <= n and w <= clon <= e:
                bbox = (b["minlat"], b["minlon"], b["maxlat"], b["maxlon"])
                city.candidates.append(Candidate(el["id"], name, level, bbox))


# --- сопоставление и выбор районов ---
def norm(name: str) -> str:
    name = name.lower().replace("ё", "е").strip()
    while (stripped := _PREFIXES.sub("", name).strip()) != name:
        name = stripped
    return name


def pick_city(loc: Locality, relation_ids: list[int]) -> Boundary | None:
    """Из кандидатов — отношение, полигон которого содержит центр пункта; детальнее уровень — лучше."""
    point = Point(loc.lon, loc.lat)
    good = [
        b
        for b in lookup(relation_ids).values()
        if b.geom is not None and b.geom.buffer(CENTER_TOLERANCE_DEG).contains(point)
    ]
    return max(good, key=lambda b: b.admin_level) if good else None


def pick_districts(city: City) -> list[tuple[Boundary, BaseGeometry]]:
    city_geom = city.boundary.geom
    assert city_geom is not None
    by_level: dict[int, list[Candidate]] = defaultdict(list)
    for c in city.candidates:
        by_level[c.admin_level].append(c)
    for level in sorted(by_level):
        cands = by_level[level][:MAX_CANDIDATES_PER_LEVEL]
        geoms = lookup([c.id for c in cands])
        chosen = []
        for c in cands:
            b = geoms.get(c.id)
            if b is None or b.geom is None or b.geom.area <= 0:
                continue
            part = b.geom.intersection(city_geom)
            if part.area / b.geom.area >= MIN_INSIDE_SHARE:
                b.name, b.admin_level = c.name, c.admin_level  # из тегов OSM (name:ru приоритетнее)
                chosen.append((b, part))
        if len(chosen) < 2:
            continue
        coverage = unary_union([g for _, g in chosen]).area / city_geom.area
        if coverage >= MIN_DISTRICT_COVERAGE:
            return chosen
    return []


def simplified(geom: BaseGeometry) -> bytes:
    g = geom.simplify(SIMPLIFY_DEG, preserve_topology=True)
    if not g.is_valid:
        g = g.buffer(0)
    return bytes(wkb.dumps(g))


# --- сборка ---
def save_city(session: Session, city: City, chosen: list[tuple[Boundary, BaseGeometry]]) -> int:
    """Заменять районы только после успешного получения всех геометрий города."""
    loc = city.loc
    assert city.boundary.geom is not None
    session.merge(
        CityArea(
            locality_id=loc.id, osm_id=city.boundary.id,
            admin_level=city.boundary.admin_level, geom_wkb=simplified(city.boundary.geom),
        )
    )
    # Один район нельзя перепривязать другому пункту при частичной пересборке.
    conflicts = set(session.scalars(select(District.id).where(District.locality_id != loc.id)))
    chosen = [(b, g) for b, g in chosen if b.id not in conflicts]
    session.execute(delete(District).where(District.locality_id == loc.id))
    session.add_all(
        District(
            id=b.id, locality_id=loc.id, name=b.name,
            admin_level=b.admin_level, geom_wkb=simplified(g),
        )
        for b, g in chosen
    )
    session.commit()
    return len(chosen)


def completed(session: Session, loc_id: int, progress: dict[str, Any]) -> bool:
    """Контрольная точка действительна только вместе с сохранёнными строками БД."""
    entry = progress.get(str(loc_id), {})
    if entry.get("version") != CACHE_VERSION or entry.get("status") != "done":
        return False
    city = session.get(CityArea, loc_id)
    districts = list(session.scalars(select(District.id).where(District.locality_id == loc_id)))
    return (
        city is not None and city.osm_id == entry.get("osm_id")
        and len(districts) == entry.get("districts")
    )


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--min-population", type=int, default=MIN_POPULATION)
    ap.add_argument("--only", help="только пункт с этим названием (проверка)")
    ap.add_argument("--country", choices=["RU", "KZ", "BY"], help="только указанная страна")
    ap.add_argument("--limit", type=int, help="обработать не больше указанного числа пунктов")
    ap.add_argument("--refresh", action="store_true", help="пересобрать завершённые города из кэша")
    args = ap.parse_args()
    if args.limit is not None and args.limit < 1:
        ap.error("--limit должен быть положительным")
    if not GEO_DB.exists():
        sys.exit("Нет data/geo.sqlite — сначала tools/build_geo.py")

    progress_path = CACHE / "progress.json"
    try:
        progress = json.loads(progress_path.read_text("utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        progress = {}
    engine = make_geo_engine(GEO_DB)
    GeoBase.metadata.create_all(engine, tables=[CityArea.__table__, District.__table__])
    with Session(engine) as s:
        stmt = select(Locality).where(
            Locality.population >= args.min_population, Locality.feature_code.in_(CITY_CODES)
        )
        if args.only:
            stmt = stmt.where(Locality.name == args.only)
        if args.country:
            stmt = stmt.where(Locality.country_code == args.country)
        localities = list(s.scalars(stmt.order_by(Locality.population.desc())))
        pending = [loc for loc in localities if args.refresh or not completed(s, loc.id, progress)]
        skipped = len(localities) - len(pending)
        if args.limit:
            pending = pending[:args.limit]
        print(f"Пунктов: {len(localities)}, уже готовы: {skipped}, к обработке: {len(pending)}")
        saved = failed = missing = 0
        wd: dict[int, list[int]] = {}
        wd_until = 0
        wd_retry_at = 0.0
        failed_batches = 0
        # Результаты сохраняются по одному городу, а не после всей сетевой фазы.
        for k in range(0, len(pending), CITIES_PER_OVERPASS):
            batch = pending[k:k + CITIES_PER_OVERPASS]
            if k >= wd_until and time.monotonic() >= wd_retry_at:
                try:
                    # Один запрос на 150 городов и пакетная загрузка геометрий вместо
                    # двух запросов Nominatim на каждый город. Сеть остаётся последовательной.
                    chunk = pending[k:k + 150]
                    found = wikidata_relations([loc.id for loc in chunk])
                    wd.update(found)
                    wd_until = k + len(chunk)
                    lookup([osm_id for ids in found.values() for osm_id in ids])
                except RuntimeError as exc:
                    print(f"  Wikidata/геометрии: {exc}; использую кэш и поиск по названиям")
                    wd_retry_at = time.monotonic() + 60
            cities: list[City] = []
            for n, loc in enumerate(batch, k + 1):
                print(f"[{n}/{len(pending)}] {loc.name}: поиск границы")
                try:
                    stored = s.get(CityArea, loc.id)
                    boundary = (
                        Boundary(stored.osm_id, loc.name, stored.admin_level, wkb.loads(stored.geom_wkb))
                        if stored is not None and not args.refresh else None
                    )
                    boundary = boundary or pick_city(loc, wd.get(loc.id, []))
                    boundary = boundary or pick_city(loc, nominatim_search(loc))
                except RuntimeError as exc:
                    print(f"  {loc.name}: {exc}; прежние данные сохранены")
                    failed += 1
                    continue
                if boundary is None:
                    missing += 1
                    print(f"  {loc.name}: подходящая граница не найдена")
                    continue
                # Более крупный пункт имеет приоритет над вложенными с той же границей.
                owner = s.scalar(select(CityArea.locality_id).where(
                    CityArea.osm_id == boundary.id, CityArea.locality_id != loc.id,
                ))
                if owner is not None or any(c.boundary.id == boundary.id for c in cities):
                    missing += 1
                    print(f"  {loc.name}: граница уже относится к другому пункту")
                    continue
                cities.append(City(loc, boundary))
            if not cities:
                continue
            try:
                overpass_children(cities)
            except RuntimeError as exc:
                print(f"  Районы пачки: {exc}; прежние районы сохранены")
                failed += len(cities)
                failed_batches += 1
                if failed_batches >= MAX_FAILED_BATCHES:
                    print("Сервисы OSM недоступны несколько пачек подряд; повторите запуск позже")
                    break
                continue
            failed_batches = 0
            for city in cities:
                try:
                    chosen = pick_districts(city)
                except RuntimeError as exc:
                    print(f"  {city.loc.name}: {exc}; прежние районы сохранены")
                    failed += 1
                    continue
                count = save_city(s, city, chosen)
                progress[str(city.loc.id)] = {
                    "version": CACHE_VERSION, "status": "done", "osm_id": city.boundary.id,
                    "districts": count, "name": city.loc.name,
                }
                write_json(progress_path, progress)
                saved += 1
                print(f"  {city.loc.name}: сохранена граница OSM {city.boundary.id}, районов {count}")
    remaining = len(pending) - saved - failed - missing
    print(
        f"Готово: сохранено {saved}, уже готовы {skipped}, без границы {missing}, "
        f"ошибок {failed}, не обработано {remaining}"
    )
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
