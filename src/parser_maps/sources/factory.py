"""Фабрика источников: единое место, где имя источника превращается в драйвер с лимитером и кэшами."""

from __future__ import annotations

from parser_maps.app.config import Settings
from parser_maps.browser.pool import BrowserPool
from parser_maps.core.ratestore import RateStore
from parser_maps.sources.base import MapSource
from parser_maps.sources.twogis.locality import ProjectCache
from parser_maps.sources.twogis.source import TwoGisSource
from parser_maps.sources.yandex.source import YandexSource


def make_source(name: str, pool: BrowserPool, store: RateStore, settings: Settings) -> MapSource:
    if name == "2gis":
        return TwoGisSource(
            pool, store.make_limiter("2gis"), projects=ProjectCache(settings.twogis_projects_path)
        )
    if name == "yandex":
        return YandexSource(pool, store.make_limiter("yandex"))
    raise ValueError(f"Источник пока не поддержан: {name}")
