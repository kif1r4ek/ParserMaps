"""Сопоставление населённого пункта справочника с идентификатором города в URL карт.

2GIS требует в URL слаг города (2gis.ru/{slug}/search/...). Для большинства городов слаг —
это ascii-имя в нижнем регистре; для исключений — таблица. Неоднозначные случаи проверяются
вживую по заголовку страницы и кэшируются. Для Яндекса slug/gid добавится на этапе источника Яндекса.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from parser_maps.geo.repository import LocalityHit

# Исключения: (country_code, ascii-имя в нижнем регистре) -> (домен, слаг 2GIS).
# Там, где слаг не совпадает с транслитерацией имени.
_TWOGIS_OVERRIDES: dict[tuple[str, str], tuple[str, str]] = {
    ("RU", "moscow"): ("ru", "moscow"),
    ("RU", "moskva"): ("ru", "moscow"),
    ("RU", "saint petersburg"): ("ru", "spb"),
    ("RU", "sankt-peterburg"): ("ru", "spb"),
    ("RU", "st petersburg"): ("ru", "spb"),
    ("RU", "nizhniy novgorod"): ("ru", "n_novgorod"),
    ("RU", "nizhny novgorod"): ("ru", "n_novgorod"),
    ("RU", "rostov-on-don"): ("ru", "rostov"),
    ("RU", "yekaterinburg"): ("ru", "ekaterinburg"),
    ("RU", "tolyatti"): ("ru", "tlt"),
    ("KZ", "almaty"): ("kz", "almaty"),
    ("KZ", "alma-ata"): ("kz", "almaty"),
    ("KZ", "astana"): ("kz", "astana"),
    ("KZ", "nur-sultan"): ("kz", "astana"),
    ("KZ", "shymkent"): ("kz", "shymkent"),
    ("BY", "minsk"): ("by", "minsk"),
}

_DOMAIN_BY_COUNTRY = {"RU": "ru", "KZ": "kz", "BY": "by"}
_TITLE_VALID = re.compile(r"^(Карта|2ГИС)")


@dataclass(frozen=True)
class City2gis:
    domain: str  # ru | kz | by
    slug: str
    verified: bool = False

    @property
    def base_url(self) -> str:
        return f"https://2gis.{self.domain}/{self.slug}"

    @property
    def city_path(self) -> str:
        return self.slug


def _default_slug(name_ascii: str) -> str:
    s = name_ascii.strip().lower()
    s = s.replace("’", "").replace("'", "")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s


def resolve_2gis(locality: LocalityHit) -> City2gis:
    """Вернуть кандидат слага 2GIS (verified=False для догадки по ascii-имени)."""
    key = (locality.country_code, (locality.name_ascii or "").lower())
    if key in _TWOGIS_OVERRIDES:
        domain, slug = _TWOGIS_OVERRIDES[key]
        return City2gis(domain, slug, verified=True)
    domain = _DOMAIN_BY_COUNTRY.get(locality.country_code, "ru")
    return City2gis(domain, _default_slug(locality.name_ascii), verified=False)


async def verify_2gis(city: City2gis, page) -> bool:  # type: ignore[no-untyped-def]
    """Открыть город и проверить по заголовку/пути, что слаг существует. Кэшируется вызывающим."""
    import asyncio

    await page.goto(city.base_url, wait_until="domcontentloaded")
    await asyncio.sleep(1.5)
    info = await page.evaluate(
        "() => ({ path: location.pathname.split('/').filter(Boolean)[0] || '', title: document.title || '' })"
    )
    return info["path"] == city.slug and bool(_TITLE_VALID.match(info["title"]))
