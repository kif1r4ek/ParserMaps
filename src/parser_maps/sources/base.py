"""Контракт источника карт (ADR §5). Специфика 2GIS/Яндекса не протекает в core/ui."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Protocol

from parser_maps.core.models import Organization, SourceName


class SearchQuery(Protocol):
    text: str  # поисковый запрос/ниша


class MapSource(Protocol):
    name: SourceName

    # Асинхронный генератор: объявляется как обычный def, возвращающий AsyncGenerator
    # (реализации используют `async def ... yield`, что совместимо с этим контрактом).
    def search(
        self,
        query: str,
        *,
        city_path: str,
        city_name: str | None = None,
        country_code: str = "RU",
        lat: float | None = None,
        lon: float | None = None,
        max_items: int | None = None,
    ) -> AsyncGenerator[Organization, None]:
        """Фаза 1: листать выдачу, отдавать организации по мере поступления (стриминг).

        city_path — слаг-догадка города (2ГИС), city_name — название пункта, country_code — RU/KZ/BY,
        lat/lon — координаты пункта (по ним 2ГИС определяет проект, Яндекс — область поиска).
        Организации отдаются с заполненным Organization.raw (сырой ответ источника).
        Остановка — отменой задачи (CancelledError): реализация обязана освобождать окно в finally.
        """
        ...

    async def enrich(self, org: Organization) -> Organization:
        """Фаза 2: открыть карточку, дополнить недостающие поля."""
        ...
