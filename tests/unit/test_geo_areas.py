"""Районы и границы пункта из OSM в справочнике: выбор, объединение, «точка внутри» (без сети)."""

from __future__ import annotations

from shapely import wkb
from shapely.geometry import box
from sqlalchemy.orm import Session

from parser_maps.geo.area import load_area
from parser_maps.geo.db import make_geo_engine
from parser_maps.geo.repository import GeoRepository
from parser_maps.geo.schema import CityArea, Country, District, GeoBase, Locality

CITY_ID = 1496747  # условный geonames id «Новосибирска»


def _geo(tmp_path, *, with_osm: bool = True):
    path = tmp_path / "geo.sqlite"
    engine = make_geo_engine(path)
    tables = None if with_osm else [Locality.__table__]
    GeoBase.metadata.create_all(engine, tables=tables)
    with Session(engine) as s:
        s.add(Locality(id=CITY_ID, country_code="RU", admin1_code="53", name="Новосибирск",
                       name_ascii="Novosibirsk", type="city", feature_code="PPLA", population=1_600_000,
                       lat=55.03, lon=82.92))
        if with_osm:
            s.add(Country(id=1, code="RU", name="Россия"))
            # два соседних «района» 0.1° × 0.1° и граница города вокруг них
            s.add(CityArea(locality_id=CITY_ID, osm_id=1, admin_level=6,
                           geom_wkb=wkb.dumps(box(82.8, 54.9, 83.0, 55.1))))
            s.add(District(id=10, locality_id=CITY_ID, name="Центральный район", admin_level=9,
                           geom_wkb=wkb.dumps(box(82.8, 55.0, 82.9, 55.1))))
            s.add(District(id=20, locality_id=CITY_ID, name="Ленинский район", admin_level=9,
                           geom_wkb=wkb.dumps(box(82.9, 55.0, 83.0, 55.1))))
        s.commit()
    return GeoRepository(path)


def test_districts_sorted_by_name(tmp_path) -> None:
    geo = _geo(tmp_path)
    assert [d.name for d in geo.districts(CITY_ID)] == ["Ленинский район", "Центральный район"]
    assert geo.districts(999) == []


def test_area_city_and_union_of_districts(tmp_path) -> None:
    geo = _geo(tmp_path)
    city = load_area(geo.area_wkb(CITY_ID))
    assert city.contains(54.95, 82.85)  # южная часть города вне обоих районов
    one = load_area(geo.area_wkb(CITY_ID, [10]))
    assert one.contains(55.05, 82.85) and not one.contains(55.05, 82.95)
    both = load_area(geo.area_wkb(CITY_ID, [10, 20]))
    assert both.contains(55.05, 82.85) and both.contains(55.05, 82.95) and not both.contains(54.95, 82.85)
    assert both.bounds == (82.8, 55.0, 83.0, 55.1)


def test_area_edge_buffer_and_box(tmp_path) -> None:
    area = load_area(_geo(tmp_path).area_wkb(CITY_ID, [10]))
    assert area.contains(55.05, 82.9015)  # ~100 м за границей — допуск у граничных улиц
    assert not area.contains(55.05, 82.92)
    assert area.intersects_box(82.85, 55.05, 82.95, 55.2) and not area.intersects_box(83.5, 56, 83.6, 56.1)


def test_old_geo_without_osm_tables(tmp_path) -> None:
    geo = _geo(tmp_path, with_osm=False)
    assert geo.districts(CITY_ID) == [] and geo.area_wkb(CITY_ID) is None
