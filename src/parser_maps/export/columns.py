"""Единая раскладка колонок для таблицы и экспорта."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from parser_maps.core.models import Organization


def _hours(org: Organization) -> str:
    wh = org.working_hours
    if not wh:
        return ""
    if wh.around_the_clock:
        return "круглосуточно"
    days = {"Mon": "Пн", "Tue": "Вт", "Wed": "Ср", "Thu": "Чт", "Fri": "Пт", "Sat": "Сб", "Sun": "Вс"}
    parts = []
    for code, ru in days.items():
        intervals = wh.by_day.get(code)
        if intervals:
            parts.append(f"{ru} " + ", ".join(f"{a}–{b}" for a, b in intervals))
    return "; ".join(parts)


@dataclass(frozen=True)
class Column:
    key: str
    title: str
    value: Callable[[Organization], str]


COLUMNS: list[Column] = [
    Column("name", "Название", lambda o: o.name),
    Column("source", "Источник", lambda o: str(o.source)),
    Column("card_url", "Ссылка на карточку", lambda o: o.card_url),
    Column("address", "Адрес", lambda o: o.address or ""),
    Column("phones", "Телефоны", lambda o: ", ".join(p.value for p in o.phones)),
    Column("has_website", "Есть сайт", lambda o: "да" if o.has_website else "нет"),
    Column("websites", "Сайт", lambda o: ", ".join(w.value for w in o.websites)),
    Column("emails", "Email", lambda o: ", ".join(e.value for e in o.emails)),
    Column("socials", "Соцсети", lambda o: ", ".join(f"{s.label}:{s.value}" for s in o.socials)),
    Column("description", "Описание", lambda o: o.description or ""),
    Column("rubrics", "Рубрики", lambda o: ", ".join(o.rubrics)),
    Column("hours", "Часы работы", _hours),
    Column("branch_count", "Филиалов", lambda o: str(o.branch_count) if o.branch_count else ""),
    Column("lat", "Широта", lambda o: f"{o.lat:.6f}" if o.lat is not None else ""),
    Column("lon", "Долгота", lambda o: f"{o.lon:.6f}" if o.lon is not None else ""),
]

COLUMN_BY_KEY = {c.key: c for c in COLUMNS}
DEFAULT_KEYS = [c.key for c in COLUMNS]


def row_values(org: Organization, keys: list[str]) -> list[str]:
    return [COLUMN_BY_KEY[k].value(org) for k in keys]
