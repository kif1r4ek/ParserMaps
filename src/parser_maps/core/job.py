"""Спецификация задачи парсинга."""

from __future__ import annotations

from dataclasses import dataclass, field

from parser_maps.core.models import EnrichPolicy, Mode, Place, SourceName


@dataclass
class JobSpec:
    mode: Mode
    query: str
    city_path: str  # слаг города для URL источника (из CityResolver)
    city_name: str | None = None
    country_code: str = "RU"
    lat: float | None = None  # координаты пункта (Яндекс ищет по ним)
    lon: float | None = None
    population: int = 0
    area_wkb: bytes | None = field(default=None, repr=False)  # граница города/районов (OSM)
    area_key: str = ""  # "" — весь пункт, иначе id выбранных районов
    area_label: str | None = None  # «Центральный, Ленинский» — для истории
    enrich_policy: EnrichPolicy = EnrichPolicy.FILTERED
    max_items: int | None = None  # ограничение фазы 1 (None = вся выдача)
    whole_country: bool = False

    @property
    def place(self) -> Place:
        return Place(
            city_path=self.city_path,
            name=self.city_name,
            country_code=self.country_code,
            lat=self.lat,
            lon=self.lon,
            population=self.population,
            area_wkb=self.area_wkb,
            area_key=self.area_key,
            whole_country=self.whole_country,
        )


def wants_enrich(*, source: SourceName, has_website: bool, policy: EnrichPolicy) -> bool:
    """Нужно ли обогащать организацию (фаза 2) при данной политике.

    FILTERED = «без сайта». Для Яндекса наличие сайта известно из списка → можно не открывать
    карточки тех, у кого сайт есть. Для 2GIS сайт виден только в карточке → обогащаем все,
    а фильтр «без сайта» применяется уже к показу/экспорту.
    """
    if policy is EnrichPolicy.NONE:
        return False
    if policy is EnrichPolicy.ALL:
        return True
    # FILTERED
    if source is SourceName.YANDEX:
        return not has_website
    return True
