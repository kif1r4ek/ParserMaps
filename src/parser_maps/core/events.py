"""События прогресса движка (связь оркестратора с UI/CLI)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Phase(StrEnum):
    PLANNING = "planning"
    SEARCH = "search"  # фаза 1
    ENRICH = "enrich"  # фаза 2
    DONE = "done"
    PAUSED = "paused"
    ERROR = "error"


@dataclass
class Progress:
    phase: Phase
    found: int = 0  # найдено в фазе 1
    enriched: int = 0  # обогащено в фазе 2
    enrich_total: int = 0  # сколько запланировано к обогащению
    total: int | None = None  # сообщённый источником total выдачи
    rate: float = 0.0  # орг/с (фаза 1) или безопасная частота
    message: str = ""


@dataclass
class OrgFound:
    """Одна организация появилась/обновилась — для стриминга в таблицу UI."""

    source_id: str
    source: str
    enriched: bool
    org: object = None  # Organization (object, чтобы не создавать цикл импорта)


@dataclass
class HybridReady:
    """Результат Гибрида готов — строки сопоставления для таблицы."""

    rows: list = field(default_factory=list)  # list[HybridRow]
    matched: int = 0
    only_2gis: int = 0
    only_yandex: int = 0
