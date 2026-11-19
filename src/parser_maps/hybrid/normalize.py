"""Нормализация полей для сопоставления карточек (ADR §10.1). Чистые функции, без сети."""

from __future__ import annotations

import math
import re

import phonenumbers

from parser_maps.core.models import Organization

# Организационно-правовые формы (РФ/КЗ/РБ) — удаляем из названия.
_OPF = {
    "ооо", "оао", "зао", "пао", "ао", "нао", "ип", "чп", "одо", "уп", "руп", "купп",
    "тоо", "нпф", "оо", "гуп", "муп", "фгуп", "ано", "нко", "пк", "спк",
}
_OPF_RE = re.compile(r"\b(" + "|".join(sorted(_OPF, key=len, reverse=True)) + r")\b", re.IGNORECASE)
_QUOTES = "«»\"'“”„`"
_STREET_WORDS = {
    "улица", "ул", "проспект", "пр", "прт", "пркт", "переулок", "пер", "шоссе", "ш",
    "бульвар", "б-р", "бр", "набережная", "наб", "площадь", "пл", "дом", "д", "корпус",
    "к", "строение", "стр", "литера", "лит", "город", "г", "область", "обл",
}
_NON_WORD = re.compile(r"[^0-9a-zа-яё]+", re.IGNORECASE)


def norm_name(name: str) -> str:
    s = name.lower().replace("ё", "е")
    s = "".join(ch for ch in s if ch not in _QUOTES)
    s = _OPF_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def norm_domain(url: str) -> str:
    s = url.strip().lower()
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^www\.", "", s)
    s = s.split("/")[0]
    return s


def norm_phone(raw: str, country_code: str = "RU") -> str | None:
    try:
        num = phonenumbers.parse(raw, country_code)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(num):
        # всё равно нормализуем до E.164, если цифр достаточно
        digits = re.sub(r"\D", "", raw)
        return f"+{digits}" if len(digits) >= 10 else None
    return phonenumbers.format_number(num, phonenumbers.PhoneNumberFormat.E164)


def norm_address_tokens(address: str | None) -> set[str]:
    if not address:
        return set()
    tokens = _NON_WORD.split(address.lower().replace("ё", "е"))
    return {t for t in tokens if t and t not in _STREET_WORDS and len(t) > 1}


def phones_set(org: Organization, country_code: str = "RU") -> set[str]:
    out = set()
    for p in org.phones:
        norm = norm_phone(p.value, country_code)
        if norm:
            out.add(norm)
    return out


def domains_set(org: Organization) -> set[str]:
    return {norm_domain(w.value) for w in org.websites if w.value}


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))
