"""Контракт источника карт (ADR §5). Специфика 2GIS/Яндекса не протекает в core/ui."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Protocol

from parser_maps.core.models import Organization, Place, SourceName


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
        place: Place,
        max_items: int | None = None,
    ) -> AsyncGenerator[Organization, None]:
        """Фаза 1: листать выдачу, отдавать организации по мере поступления (стриминг).

        place — населённый пункт: слаг-догадка (2ГИС), название, страна, координаты, население
        (по координатам 2ГИС определяет проект, Яндекс — область поиска и сетку квадратов).
        Организации отдаются с заполненным Organization.raw (сырой ответ источника).
        Остановка — отменой задачи (CancelledError): реализация обязана освобождать окно в finally.
        """
        ...

    async def enrich(self, org: Organization) -> Organization:
        """Фаза 2: открыть карточку, дополнить недостающие поля."""
        ...
