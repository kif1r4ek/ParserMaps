"""Чистые функции разбора ответов Яндекс Карт → доменные модели.

Формат подтверждён на этапе 0/3 (docs/SPIKE_0.md). Список `/maps/api/search` уже содержит
телефоны, сайты, часы, координаты, рубрики и соцсети; «Об организации» и email — только в карточке.
"""

from __future__ import annotations

from typing import Any

from parser_maps.core.models import Contact, Organization, SourceName, WorkingHours

_DAY_CODES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def card_url(seoname: str | None, org_id: str) -> str:
    if seoname:
        return f"https://yandex.ru/maps/org/{seoname}/{org_id}"
    return f"https://yandex.ru/maps/org/{org_id}"


def _parse_hours(working_time: list[Any] | None, text: str | None) -> WorkingHours | None:
    if not working_time and not text:
        return None
    wh = WorkingHours(raw_text=text)
    # workingTime — 7 элементов (Пн..Вс), каждый — список интервалов {from:{hours,minutes}, to:{...}}
    if isinstance(working_time, list):
        for i, day in enumerate(working_time[:7]):
            if not isinstance(day, list):
                continue
            intervals = []
            for iv in day:
                frm, to = iv.get("from"), iv.get("to")
                if frm and to:
                    intervals.append((_hm(frm), _hm(to)))
            if intervals:
                wh.by_day[_DAY_CODES[i]] = intervals
        if all(
            any(iv == ("00:00", "00:00") for iv in day) for day in wh.by_day.values()
        ) and len(wh.by_day) == 7:
            wh.around_the_clock = True
    if not wh.by_day and not text:
        return None
    return wh


def _hm(t: dict[str, Any]) -> str:
    return f"{int(t.get('hours', 0)):02d}:{int(t.get('minutes', 0)):02d}"


def _socials(links: list[Any] | None) -> list[Contact]:
    out = []
    for link in links or []:
        if isinstance(link, dict) and link.get("href"):
            out.append(Contact(kind="social", value=link["href"], label=link.get("type")))
    return out


def parse_item(item: dict[str, Any]) -> Organization:
    org_id = str(item.get("id", ""))
    seoname = item.get("seoname")
    coords = item.get("coordinates") or [None, None]  # [lon, lat]
    lon, lat = (coords + [None, None])[:2]
    rubrics = [c.get("name") for c in item.get("categories") or [] if c.get("name")]
    phones = [
        Contact(kind="phone", value=p.get("value") or p.get("number"), raw=p.get("number"))
        for p in item.get("phones") or []
        if p.get("value") or p.get("number")
    ]
    websites = [Contact(kind="website", value=u) for u in item.get("urls") or [] if u]
    org = Organization(
        source=SourceName.YANDEX,
        source_id=org_id,
        name=item.get("title") or "",
        card_url=card_url(seoname, org_id),
        address=item.get("fullAddress") or item.get("address"),
        lat=lat,
        lon=lon,
        rubrics=rubrics,
        phones=phones,
        websites=websites,
        socials=_socials(item.get("socialLinks")),
        working_hours=_parse_hours(item.get("workingTime"), item.get("workingTimeText")),
        enriched=False,  # «Об организации»/email появятся при обогащении карточки
        raw=item,
    )
    return org


def parse_search_page(payload: dict[str, Any]) -> tuple[list[Organization], int | None]:
    data = payload.get("data") or {}
    items = [i for i in data.get("items") or [] if i.get("type") == "business"]
    orgs = [parse_item(i) for i in items]
    return orgs, data.get("totalResultCount")


def _find_results(state: dict[str, Any]) -> dict[str, Any] | None:
    """Блок результатов поиска в state-view: обычно state.stack[0].results."""
    for frame in state.get("stack") or []:
        if isinstance(frame, dict) and isinstance(frame.get("results"), dict):
            res = frame["results"]
            if isinstance(res.get("items"), list):
                return res
    return None


def parse_state(state: dict[str, Any]) -> tuple[list[Organization], Any]:
    """Первая страница выдачи из <script class="state-view"> (SSR, API её не возвращает).

    Формат элементов совпадает с /maps/api/search. Возвращает (организации, requestBounds),
    где requestBounds — [[lon1, lat1], [lon2, lat2]] — границы области поиска (у города — город).
    """
    res = _find_results(state)
    if res is None:
        return [], None
    items = [i for i in res.get("items") or [] if isinstance(i, dict) and i.get("type") == "business"]
    return [parse_item(i) for i in items], res.get("requestBounds")
