"""Доменные модели приложения (независимы от источника и хранилища)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class SourceName(StrEnum):
    TWOGIS = "2gis"
    YANDEX = "yandex"


class Mode(StrEnum):
    TWOGIS = "2gis"
    YANDEX = "yandex"
    HYBRID = "hybrid"


class EnrichPolicy(StrEnum):
    """Какие карточки обогащать в фазе 2."""

    NONE = "none"
    FILTERED = "filtered"  # только прошедшие фильтр (по умолчанию «без сайта»)
    ALL = "all"


@dataclass(frozen=True)
class Place:
    """Область задачи — населённый пункт, выбранные районы или страна."""

    city_path: str  # догадка слага города по имени (2ГИС уточняет проект по координатам)
    name: str | None = None
    country_code: str = "RU"
    lat: float | None = None
    lon: float | None = None
    population: int = 0  # 0 — неизвестно (у многих сёл в GeoNames); влияет на оценку площади пункта
    # Граница области поиска (WKB, OSM): город целиком или выбранные районы. None — границ нет,
    # источник сам оценивает область (Яндекс — по населению, 2ГИС — по проекту/пункту).
    area_wkb: bytes | None = field(default=None, repr=False)
    area_key: str = ""  # "" — весь пункт; иначе id выбранных районов («1,5,9») — ключ для кэша
    whole_country: bool = False


class Contact(BaseModel):
    """Нормализованный контакт (телефон/сайт/email/соцсеть)."""

    kind: str  # phone | website | email | social
    value: str
    raw: str | None = None
    label: str | None = None  # для соцсетей: vk | telegram | whatsapp | instagram …


class WorkingHours(BaseModel):
    """Часы работы: по дням недели, список интервалов 'HH:MM'-'HH:MM'."""

    by_day: dict[str, list[tuple[str, str]]] = Field(default_factory=dict)
    around_the_clock: bool = False
    raw_text: str | None = None


class Organization(BaseModel):
    """Карточка организации из одного источника (нормализованная)."""

    source: SourceName
    source_id: str
    name: str
    card_url: str
    address: str | None = None
    lat: float | None = None
    lon: float | None = None
    description: str | None = None
    rubrics: list[str] = Field(default_factory=list)
    phones: list[Contact] = Field(default_factory=list)
    websites: list[Contact] = Field(default_factory=list)
    emails: list[Contact] = Field(default_factory=list)
    socials: list[Contact] = Field(default_factory=list)
    working_hours: WorkingHours | None = None
    branch_count: int | None = None
    enriched: bool = False  # прошла ли фаза 2 (есть ли данные из карточки)
    # Сырой ответ источника (ADR-6): пишется в БД сжатым и сбрасывается оркестратором после записи,
    # чтобы не держать JSON в памяти UI. В model_dump/экспорт не попадает.
    raw: dict[str, Any] | None = Field(default=None, exclude=True, repr=False)

    @property
    def has_website(self) -> bool:
        return bool(self.websites)

    @property
    def has_phone(self) -> bool:
        return bool(self.phones)
