"""Тесты разбора ответов 2GIS на обезличенных фикстурах (без сети)."""

from __future__ import annotations

import json
from pathlib import Path

from parser_maps.core.models import SourceName
from parser_maps.sources.twogis.parse import parse_card, parse_search_page

FIXTURES = Path(__file__).parent.parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_parse_search_page_basics() -> None:
    orgs, total = parse_search_page(_load("twogis_search.json"))
    assert total == 6729
    assert len(orgs) == 2
    first = orgs[0]
    assert first.source is SourceName.TWOGIS
    assert first.source_id == "70000001000000001"
    assert first.name == "Тестовое кафе, сеть кафе"
    assert first.card_url == "https://2gis.ru/firm/70000001000000001"
    assert first.lat == 55.73541 and first.lon == 37.613844
    assert first.rubrics == ["Кафе", "Доставка еды"]
    assert first.branch_count == 19


def test_search_page_has_no_contacts() -> None:
    # Подтверждение находки этапа 0: в списке 2GIS контактов нет → нужна фаза 2.
    orgs, _ = parse_search_page(_load("twogis_search.json"))
    assert all(not o.phones and not o.websites for o in orgs)
    assert all(o.enriched is False for o in orgs)


def test_search_page_working_hours() -> None:
    orgs, _ = parse_search_page(_load("twogis_search.json"))
    wh = orgs[0].working_hours
    assert wh is not None
    assert wh.by_day["Mon"] == [("11:00", "22:00")]
    assert wh.by_day["Sat"] == [("10:00", "23:00")]


def test_parse_card_contacts() -> None:
    org = parse_card(_load("twogis_card.json"))
    assert org is not None
    assert org.enriched is True
    assert [p.value for p in org.phones] == ["+74950000001", "+74950000002"]
    assert org.has_website
    assert org.websites[0].value == "http://example-cafe.ru"  # реальный адрес из text, не редирект
    assert org.emails[0].value == "info@example-cafe.ru"
    labels = {s.label for s in org.socials}
    assert labels == {"vkontakte", "telegram"}
    assert org.description and "кухней" in org.description


def test_card_source_id_strips_suffix() -> None:
    org = parse_card(_load("twogis_card.json"))
    assert org is not None
    assert org.source_id == "70000001000000001"  # без '_abcdef'


def test_website_label_not_treated_as_site() -> None:
    from parser_maps.sources.twogis.parse import parse_item

    item = {
        "id": "1",
        "name": "Креп",
        "contact_groups": [
            {"contacts": [
                {"type": "website", "text": "Перейти в Telegram-канал", "value": "https://t.me/krep"},
                {"type": "website", "text": "example-crepe.ru", "value": "http://link.2gis.ru/x"},
            ]}
        ],
    }
    org = parse_item(item)
    assert [w.value for w in org.websites] == ["http://example-crepe.ru"]
    assert any(s.label == "telegram" for s in org.socials)
