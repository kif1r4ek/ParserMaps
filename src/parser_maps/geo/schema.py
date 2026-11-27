"""Схема справочника географии geo.sqlite (страны → регионы → населённые пункты → районы).

Поставляется с приложением как артефакт сборки: пункты — tools/build_geo.py (GeoNames, CC-BY 4.0),
границы городов и районов — tools/build_osm_areas.py (© участники OpenStreetMap, ODbL 1.0).
"""

from __future__ import annotations

from sqlalchemy import Float, Integer, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class GeoBase(DeclarativeBase):
    pass


class Country(GeoBase):
    __tablename__ = "country"

    id: Mapped[int] = mapped_column(primary_key=True)  # geonames country id
    code: Mapped[str] = mapped_column(String(2), unique=True, index=True)  # RU | KZ | BY
    name: Mapped[str] = mapped_column(String(128))


class Region(GeoBase):
    __tablename__ = "region"
    __table_args__ = (UniqueConstraint("country_code", "admin1_code", name="uq_region"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # geonames id региона
    country_code: Mapped[str] = mapped_column(String(2), index=True)
    admin1_code: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(128), index=True)


class Locality(GeoBase):
    __tablename__ = "locality"

    id: Mapped[int] = mapped_column(primary_key=True)  # geonames id
    country_code: Mapped[str] = mapped_column(String(2), index=True)
    admin1_code: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(160), index=True)
    name_ascii: Mapped[str] = mapped_column(String(160), index=True)
    type: Mapped[str] = mapped_column(String(12), index=True)  # city | town | village
    feature_code: Mapped[str] = mapped_column(String(10))
    population: Mapped[int] = mapped_column(Integer, default=0, index=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)


class CityArea(GeoBase):
    """Граница населённого пункта из OSM (упрощённый полигон, WKB) — для области поиска и фильтра."""

    __tablename__ = "city_area"

    locality_id: Mapped[int] = mapped_column(primary_key=True)  # geonames id пункта
    osm_id: Mapped[int] = mapped_column(Integer)  # id отношения OSM
    admin_level: Mapped[int] = mapped_column(Integer)
    geom_wkb: Mapped[bytes] = mapped_column(LargeBinary)


class District(GeoBase):
    """Район (внутригородское деление) пункта из OSM."""

    __tablename__ = "district"

    id: Mapped[int] = mapped_column(primary_key=True)  # id отношения OSM
    locality_id: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(160))
    admin_level: Mapped[int] = mapped_column(Integer)
    geom_wkb: Mapped[bytes] = mapped_column(LargeBinary)
