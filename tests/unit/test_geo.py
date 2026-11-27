"""Тесты запросов геосправочника на маленькой синтетической базе."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest
from sqlalchemy.orm import Session

from parser_maps.geo.db import build_search_index, make_geo_engine
from parser_maps.geo.repository import GeoRepository
from parser_maps.geo.schema import Country, GeoBase, Locality, Region


@pytest.fixture(params=[False, True], ids=["legacy", "indexed"])
def geo_db(tmp_path, request):
    path = tmp_path / "geo.sqlite"
    engine = make_geo_engine(path)
    GeoBase.metadata.create_all(engine)
    with Session(engine) as s:
        s.add_all(
            [
                Country(id=1, code="RU", name="Россия"),
                Region(id=10, country_code="RU", admin1_code="48", name="Москва"),
                Region(id=11, country_code="RU", admin1_code="47", name="Московская Область"),
                Locality(id=100, country_code="RU", admin1_code="48", name="Москва", name_ascii="Moscow",
                         type="city", feature_code="PPLC", population=10381222, lat=55.75, lon=37.62),
                Locality(id=101, country_code="RU", admin1_code="47", name="Мытищи", name_ascii="Mytishchi",
                         type="city", feature_code="PPLA2", population=180000, lat=55.9, lon=37.7),
                Locality(id=103, country_code="RU", admin1_code="48", name="Мос", name_ascii="Mos",
                         type="town", feature_code="PPL", population=50, lat=55.6, lon=36.9),
                Locality(id=102, country_code="RU", admin1_code="47", name="Малые Вязёмы", name_ascii="Malye",
                         type="village", feature_code="PPL", population=600, lat=55.6, lon=36.9),
            ]
        )
        s.commit()
    if request.param:
        with closing(sqlite3.connect(path)) as db:
            build_search_index(db)
    return GeoRepository(path)


def test_countries_and_regions(geo_db) -> None:
    assert [c.code for c in geo_db.countries()] == ["RU"]
    regions = geo_db.regions("RU")
    assert [r.name for r in regions] == ["Москва", "Московская Область"]  # по алфавиту


def test_search_prefix_and_population_order(geo_db) -> None:
    hits = geo_db.search_localities("М", country_code="RU")
    # префикс по имени, сортировка по населению (крупные выше)
    assert [h.name for h in hits] == ["Москва", "Мытищи", "Малые Вязёмы", "Мос"]
    assert hits[0].region_name == "Москва"


@pytest.mark.parametrize("query", ["москва", "МОСКВА", "moscow", "MOSCOW"])
def test_search_ignores_case_in_russian_and_latin(geo_db, query) -> None:
    assert [h.id for h in geo_db.search_localities(query, country_code="RU")] == [100]


@pytest.mark.parametrize("query", ["малые вяземы", "МАЛЫЕ ВЯЗЁМЫ"])
def test_search_ignores_yo_variant(geo_db, query) -> None:
    assert [h.id for h in geo_db.search_localities(query, country_code="RU")] == [102]


def test_filter_by_type_and_region(geo_db) -> None:
    villages = geo_db.search_localities("", country_code="RU", types=["village"])
    assert [h.name for h in villages] == ["Малые Вязёмы"]
    in_region = geo_db.search_localities("", admin1_code="47")
    assert {h.name for h in in_region} == {"Мытищи", "Малые Вязёмы"}


def test_min_population(geo_db) -> None:
    big = geo_db.search_localities("", min_population=1_000_000)
    assert [h.name for h in big] == ["Москва"]


def test_get_locality(geo_db) -> None:
    loc = geo_db.get_locality(101)
    assert loc is not None and loc.name == "Мытищи" and loc.region_name == "Московская Область"
    assert geo_db.get_locality(999) is None


@pytest.mark.parametrize("query", ["Мос", "MOS"])
def test_exact_name_precedes_larger_prefix_before_limit(geo_db, query) -> None:
    assert [h.id for h in geo_db.search_localities(query, limit=1)] == [103]


@pytest.mark.parametrize("query", ["%", "_"])
def test_wildcards_are_literal(geo_db, query) -> None:
    assert geo_db.search_localities(query) == []
