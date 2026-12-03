"""Запросы к справочнику географии для выбора в интерфейсе (FR-02)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from shapely import wkb
from shapely.ops import unary_union
from sqlalchemy import ColumnElement, Integer, String, column, func, inspect, select, table
from sqlalchemy.orm import Session, sessionmaker

from parser_maps.geo.db import make_geo_engine, search_key
from parser_maps.geo.schema import CityArea, Country, District, Locality, Region

_SEARCH = table("locality_search", column("name_key", String), column("locality_id", Integer))


@dataclass(frozen=True)
class DistrictInfo:
    id: int  # id отношения OSM
    name: str


@dataclass(frozen=True)
class CountryHit:
    code: str
    name: str


@dataclass(frozen=True)
class LocalityHit:
    id: int
    name: str
    name_ascii: str
    type: str
    population: int
    region_name: str | None
    country_code: str
    lat: float
    lon: float


class GeoRepository:
    """Чтение справочника. Приложение открывает geo.sqlite только на чтение."""

    def __init__(self, geo_db_path: Path) -> None:
        self._engine = make_geo_engine(geo_db_path)
        self._Session = sessionmaker(self._engine)
        # Справочник старой сборки может быть без границ OSM — тогда районов просто нет.
        tables = set(inspect(self._engine).get_table_names())
        self._has_search_index = "locality_search" in tables
        self._has_osm = {"city_area", "district"} <= tables

    def _session(self) -> Session:
        return self._Session()

    def countries(self) -> list[Country]:
        with self._session() as s:
            return list(s.scalars(select(Country).order_by(Country.name)))

    def regions(self, country_code: str) -> list[Region]:
        with self._session() as s:
            stmt = select(Region).where(Region.country_code == country_code).order_by(Region.name)
            return list(s.scalars(stmt))

    def search_localities(
        self,
        query: str = "",
        *,
        country_code: str | None = None,
        admin1_code: str | None = None,
        types: list[str] | None = None,
        min_population: int = 0,
        limit: int = 100,
    ) -> list[LocalityHit]:
        """Сначала точное название, затем совпадения по началу. В каждой группе выше крупные пункты."""
        with self._session() as s:
            stmt = select(Locality, Region.name).join(
                Region,
                (Region.country_code == Locality.country_code)
                & (Region.admin1_code == Locality.admin1_code),
                isouter=True,
            )
            key = search_key(query.strip())
            if key:
                # LIKE с ESCAPE использует диапазон B-дерева и воспринимает ввод буквально.
                prefix = key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                exact: ColumnElement[bool]
                if self._has_search_index:
                    ids = select(_SEARCH.c.locality_id)
                    matches = ids.where(_SEARCH.c.name_key.like(prefix, escape="\\"))
                    stmt = stmt.where(Locality.id.in_(matches))
                    exact = Locality.id.in_(ids.where(_SEARCH.c.name_key == key))
                else:
                    # Справочник предыдущей сборки также можно использовать без перезаписи.
                    native = func.geo_search_key(Locality.name)
                    ascii_name = func.geo_search_key(Locality.name_ascii)
                    stmt = stmt.where(native.like(prefix, escape="\\") | ascii_name.like(prefix, escape="\\"))
                    exact = (native == key) | (ascii_name == key)
                stmt = stmt.order_by(exact.desc())
            if country_code:
                stmt = stmt.where(Locality.country_code == country_code)
            if admin1_code:
                stmt = stmt.where(Locality.admin1_code == admin1_code)
            if types:
                stmt = stmt.where(Locality.type.in_(types))
            if min_population > 0:
                stmt = stmt.where(Locality.population >= min_population)
            stmt = stmt.order_by(Locality.population.desc(), Locality.name, Locality.id).limit(limit)
            return [
                LocalityHit(
                    id=loc.id,
                    name=loc.name,
                    name_ascii=loc.name_ascii,
                    type=loc.type,
                    population=loc.population,
                    region_name=region_name,
                    country_code=loc.country_code,
                    lat=loc.lat,
                    lon=loc.lon,
                )
                for loc, region_name in s.execute(stmt).all()
            ]

    def get_locality(self, locality_id: int) -> LocalityHit | None:
        hits = []
        with self._session() as s:
            row = s.get(Locality, locality_id)
            if row is None:
                return None
            region = s.scalar(
                select(Region.name).where(
                    Region.country_code == row.country_code, Region.admin1_code == row.admin1_code
                )
            )
            hits.append(
                LocalityHit(
                    id=row.id,
                    name=row.name,
                    name_ascii=row.name_ascii,
                    type=row.type,
                    population=row.population,
                    region_name=region,
                    country_code=row.country_code,
                    lat=row.lat,
                    lon=row.lon,
                )
            )
        return hits[0]

    # --- границы OSM (районы, область поиска) ---
    def districts(self, locality_id: int) -> list[DistrictInfo]:
        if not self._has_osm:
            return []
        with self._session() as s:
            stmt = select(District.id, District.name).where(District.locality_id == locality_id)
            return [DistrictInfo(i, n) for i, n in s.execute(stmt.order_by(District.name)).all()]

    def area_wkb(self, locality_id: int, district_ids: list[int] | None = None) -> bytes | None:
        """WKB области поиска: объединение выбранных районов, иначе граница пункта (None — нет данных)."""
        if not self._has_osm:
            return None
        with self._session() as s:
            if district_ids:
                blobs = list(
                    s.scalars(
                        select(District.geom_wkb).where(
                            District.locality_id == locality_id, District.id.in_(district_ids)
                        )
                    )
                )
                if not blobs:
                    return None
                if len(blobs) == 1:
                    return blobs[0]
                return bytes(wkb.dumps(unary_union([wkb.loads(b) for b in blobs])))
            return s.scalar(select(CityArea.geom_wkb).where(CityArea.locality_id == locality_id))
