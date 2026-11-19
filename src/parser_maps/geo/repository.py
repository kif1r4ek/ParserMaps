"""Запросы к справочнику географии для выбора в интерфейсе (FR-02)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from parser_maps.geo.db import make_geo_engine
from parser_maps.geo.schema import Country, Locality, Region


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
        """Поиск населённых пунктов с фильтрами. Сортировка по населению (крупные выше)."""
        with self._session() as s:
            stmt = select(Locality, Region.name).join(
                Region,
                (Region.country_code == Locality.country_code)
                & (Region.admin1_code == Locality.admin1_code),
                isouter=True,
            )
            if query:
                like = f"{query.strip()}%"
                stmt = stmt.where(
                    func.lower(Locality.name).like(func.lower(like))
                    | func.lower(Locality.name_ascii).like(func.lower(like))
                )
            if country_code:
                stmt = stmt.where(Locality.country_code == country_code)
            if admin1_code:
                stmt = stmt.where(Locality.admin1_code == admin1_code)
            if types:
                stmt = stmt.where(Locality.type.in_(types))
            if min_population > 0:
                stmt = stmt.where(Locality.population >= min_population)
            stmt = stmt.order_by(Locality.population.desc(), Locality.name).limit(limit)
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
