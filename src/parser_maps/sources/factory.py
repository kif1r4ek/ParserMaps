"""Фабрика источников: единое место, где имя источника превращается в драйвер с лимитером и кэшами."""

from __future__ import annotations

from parser_maps.app.config import Settings
from parser_maps.browser.pool import BrowserPool
from parser_maps.core.ratestore import RateStore
from parser_maps.sources.base import MapSource
from parser_maps.sources.twogis.locality import ProjectCache
from parser_maps.sources.twogis.source import TwoGisSource
from parser_maps.sources.yandex.source import YandexSource


def make_source(
    name: str, pool: BrowserPool, store: RateStore, settings: Settings, *, search_windows: int | None = None
) -> MapSource:
    """search_windows — сколько окон пула Яндекс занимает под квадраты поиска (по умолчанию
    все, кроме одного: оно остаётся обогащению карточек)."""
    if name == "2gis":
        return TwoGisSource(
            pool, store.make_limiter("2gis"), projects=ProjectCache(settings.twogis_projects_path)
        )
    if name == "yandex":
        windows = search_windows if search_windows is not None else max(1, pool.size - 1)
        return YandexSource(pool, store.make_limiter("yandex"), search_windows=windows)
    raise ValueError(f"Источник пока не поддержан: {name}")
