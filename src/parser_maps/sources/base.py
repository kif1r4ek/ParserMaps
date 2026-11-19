"""Контракт источника карт (ADR §5). Специфика 2GIS/Яндекса не протекает в core/ui."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol

from parser_maps.core.models import Organization, SourceName


class SearchQuery(Protocol):
    text: str  # поисковый запрос/ниша


class MapSource(Protocol):
    name: SourceName

    # Асинхронный генератор: объявляется как обычный def, возвращающий AsyncIterator
    # (реализации используют `async def ... yield`, что совместимо с этим контрактом).
    def search(
        self,
        query: str,
        *,
        city_path: str,
        lat: float | None = None,
        lon: float | None = None,
        max_items: int | None = None,
    ) -> AsyncIterator[Organization]:
        """Фаза 1: листать выдачу, отдавать организации по мере поступления (стриминг).

        city_path — слаг города (2ГИС). lat/lon — координаты пункта (Яндекс ищет по ним).
        """
        ...

    async def enrich(self, org: Organization) -> Organization:
        """Фаза 2: открыть карточку, дополнить недостающие поля."""
        ...
