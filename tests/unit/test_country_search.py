"""Общенациональная выдача сохраняет границы, лимит и дедупликацию на уровне задачи."""

from __future__ import annotations

from contextlib import asynccontextmanager

import pytest

from parser_maps.core.models import Organization, Place, SourceName
from parser_maps.geo.country import country_area
from parser_maps.sources.twogis.source import TwoGisSource
from parser_maps.sources.yandex.source import YandexSource
from parser_maps.sources.yandex.tiling import Tile, cover_country


def _org(source: SourceName, key: str, lat: float = 53.9, lon: float = 27.55) -> Organization:
    return Organization(
        source=source, source_id=key, name=key, card_url="https://example.com", lat=lat, lon=lon
    )


@pytest.mark.asyncio
async def test_2gis_country_limits_unique_results(monkeypatch) -> None:
    from parser_maps.sources.twogis import source as mod

    source = TwoGisSource(None)
    aliases = []
    closed = []

    async def fake_search(_query, *, place):
        aliases.append(place.city_path)
        try:
            yield _org(SourceName.TWOGIS, "duplicate")
            yield _org(SourceName.TWOGIS, "outside", 55.75, 37.62)
            if len(aliases) == 2:
                yield _org(SourceName.TWOGIS, "second")
        finally:
            closed.append(place.city_path)

    monkeypatch.setattr(mod, "country_project_aliases", lambda _code: ("minsk", "zaslavl", "third"))
    monkeypatch.setattr(source, "search", fake_search)
    place = Place("country:BY", country_code="BY", whole_country=True)
    orgs = [org async for org in source._search_country("кафе", place, 2)]
    assert [org.source_id for org in orgs] == ["duplicate", "second"]
    assert aliases == closed == ["minsk", "zaslavl"]


@pytest.mark.asyncio
async def test_yandex_country_filters_and_deduplicates(monkeypatch) -> None:
    from parser_maps.sources.yandex import source as mod

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield None

    source = YandexSource(Pool())
    scanned = []

    async def scan(_session, url, tile, out):
        assert "mode=search" in url and url.startswith("https://yandex.ru/maps/?")
        scanned.append(tile)
        await out.put(_org(SourceName.YANDEX, "duplicate"))
        await out.put(_org(SourceName.YANDEX, "outside", 55.75, 37.62))
        if len(scanned) == 2:
            await out.put(_org(SourceName.YANDEX, "second"))
        return False

    tiles = [Tile(53.9, 27.55, 9), Tile(53.6, 25.8, 9)]
    monkeypatch.setattr(mod, "cover_country", lambda _area: tiles)
    monkeypatch.setattr(source, "_scan_tile", scan)
    place = Place("country:BY", country_code="BY", whole_country=True)
    orgs = [org async for org in source.search("кафе", place=place)]
    assert scanned == tiles
    assert [org.source_id for org in orgs] == ["duplicate", "second"]


def test_country_grid_reaches_both_sides_of_antimeridian() -> None:
    tiles = cover_country(country_area("RU"))
    assert any(t.lon < -170 for t in tiles)
    assert any(t.lon > 170 for t in tiles)
    for lat, lon in [(55.75, 37.62), (55.03, 82.92), (43.12, 131.89), (54.71, 20.51)]:
        assert any(
            abs(t.lon - lon) <= dx / 2 and abs(t.lat - lat) <= dy / 2
            for t in tiles
            for dx, dy in [t.span_deg()]
        ), (lat, lon)
