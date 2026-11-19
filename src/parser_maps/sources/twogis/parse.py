"""Чистые функции разбора JSON-ответов 2GIS → доменные модели.

Без сети и Playwright — тестируются на обезличенных записях (tests/fixtures/).
Форматы подтверждены на этапе 0 (docs/SPIKE_0.md):
  список   — result.items[] из catalog.api.2gis.ru/3.0/items (без контактов)
  карточка — result.items[0] из catalog.api.2gis.ru/3.0/items/byid (с contact_groups)
"""

from __future__ import annotations

import re
from typing import Any

from parser_maps.core.models import Contact, Organization, SourceName, WorkingHours

# день 2GIS -> короткий код
_DAYS = {"Mon": "Mon", "Tue": "Tue", "Wed": "Wed", "Thu": "Thu", "Fri": "Fri", "Sat": "Sat", "Sun": "Sun"}

_SOCIAL_HOSTS = {
    "vk.com": "vk",
    "vkontakte": "vk",
    "t.me": "telegram",
    "telegram": "telegram",
    "wa.me": "whatsapp",
    "whatsapp": "whatsapp",
    "instagram": "instagram",
    "facebook": "facebook",
    "ok.ru": "ok",
    "youtube": "youtube",
}


_DOMAIN_RE = re.compile(r"^(https?://)?([a-zа-я0-9][a-zа-я0-9\-]*\.)+[a-zа-я]{2,}(/\S*)?$", re.IGNORECASE)


def card_url(source_id: str) -> str:
    return f"https://2gis.ru/firm/{source_id}"


def _looks_like_domain(text: str) -> bool:
    text = text.strip()
    return bool(text) and " " not in text and bool(_DOMAIN_RE.match(text))


def _as_url(text: str) -> str:
    return text if text.startswith("http") else f"http://{text}"


def _social_label(url: str) -> str | None:
    low = url.lower()
    for host, label in _SOCIAL_HOSTS.items():
        if host in low:
            return label
    return None


def _parse_contacts(item: dict[str, Any], org: Organization) -> None:
    """Разложить contact_groups в телефоны/сайты/email/соцсети."""
    for group in item.get("contact_groups") or []:
        for c in group.get("contacts") or []:
            ctype = c.get("type")
            if ctype == "phone":
                val = c.get("value") or c.get("text")
                if val:
                    org.phones.append(Contact(kind="phone", value=val, raw=c.get("text")))
            elif ctype == "website":
                # value часто содержит редирект link.2gis.ru — реальный адрес в text.
                # Но text бывает меткой-подписью («Перейти в Telegram-канал») — такое пропускаем.
                display = c.get("text") or ""
                if _looks_like_domain(display):
                    org.websites.append(
                        Contact(kind="website", value=_as_url(display), raw=display)
                    )
                elif (label := _social_label(display)) and c.get("value"):
                    org.socials.append(Contact(kind="social", value=c["value"], label=label))
            elif ctype == "email":
                val = c.get("value") or c.get("text")
                if val:
                    org.emails.append(Contact(kind="email", value=val))
            elif ctype in {"vkontakte", "telegram", "whatsapp", "instagram", "facebook"}:
                val = c.get("url") or c.get("value") or c.get("text")
                if val:
                    org.socials.append(Contact(kind="social", value=val, label=ctype))
            else:
                # прочие ссылки: распознаём соцсеть по хосту
                val = c.get("url") or c.get("value")
                if val and (label := _social_label(val)):
                    org.socials.append(Contact(kind="social", value=val, label=label))


def _parse_schedule(sched: dict[str, Any] | None) -> WorkingHours | None:
    if not sched:
        return None
    wh = WorkingHours()
    if sched.get("is_24x7") or sched.get("round_the_clock"):
        wh.around_the_clock = True
    for day, code in _DAYS.items():
        day_data = sched.get(day)
        if isinstance(day_data, dict):
            intervals = [
                (w["from"], w["to"]) for w in day_data.get("working_hours") or [] if "from" in w and "to" in w
            ]
            if intervals:
                wh.by_day[code] = intervals
    if not wh.by_day and not wh.around_the_clock:
        return None
    return wh


def parse_item(item: dict[str, Any]) -> Organization:
    """Разобрать один элемент (из списка или карточки) в Organization."""
    source_id = str(item.get("id", "")).split("_", 1)[0]
    point = item.get("point") or {}
    rubrics = [r.get("name") for r in item.get("rubrics") or [] if r.get("name")]
    org = Organization(
        source=SourceName.TWOGIS,
        source_id=source_id,
        name=item.get("name") or item.get("name_ex", {}).get("primary") or "",
        card_url=card_url(source_id),
        address=item.get("address_name") or item.get("address_comment"),
        lat=point.get("lat"),
        lon=point.get("lon"),
        description=item.get("description") or None,
        rubrics=rubrics,
        branch_count=(item.get("org") or {}).get("branch_count"),
        raw=item,
    )
    _parse_contacts(item, org)
    org.working_hours = _parse_schedule(item.get("schedule"))
    # карточка byid содержит contact_groups; список — нет
    org.enriched = bool(item.get("contact_groups"))
    return org


def parse_search_page(payload: dict[str, Any]) -> tuple[list[Organization], int | None]:
    """Разобрать ответ /3.0/items. Возвращает (организации, total)."""
    result = payload.get("result") or {}
    items = result.get("items") or []
    orgs = [parse_item(it) for it in items if it.get("type") in (None, "branch", "building")]
    return orgs, result.get("total")


def parse_card(payload: dict[str, Any]) -> Organization | None:
    """Разобрать ответ /3.0/items/byid."""
    items = (payload.get("result") or {}).get("items") or []
    if not items:
        return None
    return parse_item(items[0])
