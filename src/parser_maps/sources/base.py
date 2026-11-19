"""Контракт источника карт (ADR §5). Специфика 2GIS/Яндекса не протекает в core/ui."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol

from parser_maps.core.models import Organization, SourceName


class SearchQuery(Protocol):
    text: str  # поисковый запрос/ниша


class MapSource(Protocol):
    name: SourceName

    async def search(self, query: str, *, city_path: str) -> AsyncIterator[Organization]:
        """Фаза 1: листать выдачу, отдавать организации по мере поступления (стриминг)."""
        ...

    async def enrich(self, org: Organization) -> Organization:
        """Фаза 2: открыть карточку, дополнить недостающие поля."""
        ...
