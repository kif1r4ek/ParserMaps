"""Фильтры таблицы результатов (FR-09). Чистая логика — тестируется без Qt."""

from __future__ import annotations

from dataclasses import dataclass

from parser_maps.core.models import Organization


@dataclass
class ResultFilter:
    text: str = ""  # поиск по названию/адресу
    only_without_site: bool = False
    only_with_phone: bool = False
    source: str | None = None  # "2gis" | "yandex" | None
    dedup: bool = False  # убрать дубли по (источник, нормализованное имя+телефон)

    def matches(self, org: Organization) -> bool:
        if self.source and str(org.source) != self.source:
            return False
        if self.only_without_site and org.has_website:
            return False
        if self.only_with_phone and not org.has_phone:
            return False
        if self.text:
            needle = self.text.strip().lower()
            hay = f"{org.name} {org.address or ''}".lower()
            if needle not in hay:
                return False
        return True


def _dedup_key(org: Organization) -> tuple[str, str]:
    name = org.name.strip().lower()
    phone = org.phones[0].value if org.phones else ""
    return (name, phone)


def apply_filter(orgs: list[Organization], flt: ResultFilter) -> list[Organization]:
    out = [o for o in orgs if flt.matches(o)]
    if flt.dedup:
        seen: set[tuple[str, str]] = set()
        unique = []
        for o in out:
            key = _dedup_key(o)
            if key in seen:
                continue
            seen.add(key)
            unique.append(o)
        out = unique
    return out
