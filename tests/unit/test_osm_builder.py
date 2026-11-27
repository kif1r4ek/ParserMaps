"""Сборка OSM переживает сбои сети и прерывание без потери готовых районов."""

from __future__ import annotations

import importlib.util
import json
import sys
import urllib.error
from pathlib import Path

import pytest
from shapely import wkb
from shapely.geometry import box
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from parser_maps.geo.schema import CityArea, District, GeoBase, Locality


@pytest.fixture
def builder(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[2] / "tools" / "build_osm_areas.py"
    spec = importlib.util.spec_from_file_location("osm_builder_test", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(module, "GEO_DB", tmp_path / "geo.sqlite")
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    return module


def seed(builder):
    engine = create_engine(f"sqlite:///{builder.GEO_DB}")
    GeoBase.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Locality(
            id=1, name="Город", name_ascii="City", country_code="RU", admin1_code="1",
            type="city", feature_code="PPL", population=100000, lat=55, lon=83,
        ))
        session.add(CityArea(
            locality_id=1, osm_id=100, admin_level=6, geom_wkb=wkb.dumps(box(82, 54, 84, 56)),
        ))
        session.add(District(
            id=101, locality_id=1, name="Сохранённый район", admin_level=8,
            geom_wkb=wkb.dumps(box(82, 54, 83, 56)),
        ))
        session.commit()
    return engine


def test_network_failure_preserves_existing_districts(builder, monkeypatch):
    engine = seed(builder)
    monkeypatch.setattr(sys, "argv", ["build_osm_areas.py"])
    monkeypatch.setattr(builder, "wikidata_relations", lambda _: {})

    def unavailable(_):
        raise RuntimeError("Overpass unavailable")

    monkeypatch.setattr(builder, "overpass_children", unavailable)
    with pytest.raises(SystemExit, match="1"):
        builder.main()
    with Session(engine) as session:
        assert session.get(District, 101).name == "Сохранённый район"
        assert session.get(CityArea, 1).osm_id == 100
    assert not (builder.CACHE / "progress.json").exists()


def test_resume_checks_database_and_skips_network(builder, monkeypatch):
    engine = seed(builder)
    progress = {"1": {"version": builder.CACHE_VERSION, "status": "done", "osm_id": 100, "districts": 1}}
    builder.write_json(builder.CACHE / "progress.json", progress)
    monkeypatch.setattr(sys, "argv", ["build_osm_areas.py"])
    monkeypatch.setattr(builder, "wikidata_relations", lambda _: pytest.fail("unexpected network"))
    builder.main()
    with Session(engine) as session:
        assert builder.completed(session, 1, progress)
        session.delete(session.get(District, 101))
        session.commit()
        assert not builder.completed(session, 1, progress)


def test_city_save_is_committed_before_next_city(builder):
    engine = seed(builder)
    with Session(engine) as session:
        loc = session.get(Locality, 1)
        city = builder.City(loc, builder.Boundary(100, "Город", 6, box(82, 54, 84, 56)))
        boundary = builder.Boundary(102, "Новый район", 8, box(83, 54, 84, 56))
        assert builder.save_city(session, city, [(boundary, boundary.geom)]) == 1
    with Session(engine) as session:
        assert list(session.scalars(select(District.id))) == [102]


def test_corrupt_cache_recovers_and_rate_limit_does_not_retry(builder):
    builder.CACHE.mkdir()
    (builder.CACHE / "broken.json").write_text('{"partial":', "utf-8")
    assert builder.cached("broken", lambda _: {"ok": True}) == {"ok": True}
    assert json.loads((builder.CACHE / "broken.json").read_text()) == {"ok": True}
    calls = []

    def limited(attempt):
        calls.append(attempt)
        raise urllib.error.HTTPError("https://example.test", 429, "rate limit", {}, None)

    with pytest.raises(RuntimeError, match="429"):
        builder.cached("limited", limited)
    assert calls == [0]


def test_translated_city_name_is_accepted_but_region_is_not(builder, monkeypatch):
    monkeypatch.setattr(builder, "cached", lambda *_args, **_kw: [
        {"osm_type": "relation", "osm_id": 10, "name": "Ставрополь", "type": "city"},
        {"osm_type": "relation", "osm_id": 11, "name": "Ставропольский край", "type": "administrative"},
    ])
    loc = Locality(id=1, name="Stavropol’", name_ascii="Stavropol", country_code="RU", lat=45, lon=42)
    assert builder.nominatim_search(loc) == [10]
    assert builder.norm("Муниципальное образование город Оренбург") == "оренбург"


def test_successful_overpass_mirror_is_reused(builder, monkeypatch):
    calls = []
    first, second = builder.OVERPASS[:2]

    def fetch(url, **_kwargs):
        calls.append(url)
        if url == first:
            raise urllib.error.URLError("unavailable")
        return {"elements": []}

    monkeypatch.setattr(builder, "_fetch", fetch)
    loc = Locality(id=1, name="Город", name_ascii="City", lat=55, lon=83)
    for osm_id in (100, 200):
        city = builder.City(loc, builder.Boundary(osm_id, "Город", 6, box(82, 54, 84, 56)))
        builder.overpass_children([city])
    assert calls == [first, second, second]


def test_repeated_outage_stops_before_remaining_cities(builder, monkeypatch, capsys):
    engine = seed(builder)
    with Session(engine) as session:
        session.add(Locality(
            id=2, name="Другой город", name_ascii="Other city", country_code="RU", admin1_code="1",
            type="city", feature_code="PPL", population=90000, lat=55, lon=83,
        ))
        session.add(CityArea(
            locality_id=2, osm_id=200, admin_level=6, geom_wkb=wkb.dumps(box(82, 54, 84, 56)),
        ))
        session.commit()
    monkeypatch.setattr(sys, "argv", ["build_osm_areas.py"])
    monkeypatch.setattr(builder, "CITIES_PER_OVERPASS", 1)
    monkeypatch.setattr(builder, "MAX_FAILED_BATCHES", 1)
    monkeypatch.setattr(builder, "wikidata_relations", lambda _: {})
    calls = []

    def unavailable(cities):
        calls.extend(c.loc.id for c in cities)
        raise RuntimeError("unavailable")

    monkeypatch.setattr(builder, "overpass_children", unavailable)
    with pytest.raises(SystemExit, match="1"):
        builder.main()
    assert calls == [1]
    assert "не обработано 1" in capsys.readouterr().out


def test_search_geometry_avoids_second_network_request(builder, monkeypatch):
    from shapely.geometry import mapping

    calls = []

    def fetch(url, **_kwargs):
        calls.append(url)
        return [{
            "osm_type": "relation", "osm_id": 100, "name": "Город", "type": "administrative",
            "extratags": {"admin_level": "6"}, "geojson": mapping(box(82, 54, 84, 56)),
        }]

    monkeypatch.setattr(builder, "_fetch", fetch)
    loc = Locality(id=1, name="Город", name_ascii="City", country_code="RU", lat=55, lon=83)
    ids = builder.nominatim_search(loc)
    boundary = builder.pick_city(loc, ids)
    assert boundary.id == 100 and boundary.admin_level == 6
    assert len(calls) == 1
