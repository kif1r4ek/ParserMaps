"""Тесты разбора ответов Яндекс Карт на синтетической фикстуре."""

from __future__ import annotations

import json
from pathlib import Path

from parser_maps.core.models import SourceName
from parser_maps.sources.yandex.parse import parse_search_page

FIXTURES = Path(__file__).parent.parent / "fixtures"


def _load() -> dict:
    return json.loads((FIXTURES / "yandex_search.json").read_text(encoding="utf-8"))


def test_parse_skips_non_business() -> None:
    orgs, total = parse_search_page(_load())
    assert total == 326
    assert len(orgs) == 2  # топоним отфильтрован


def test_list_has_contacts() -> None:
    org = parse_search_page(_load())[0][0]
    assert org.source is SourceName.YANDEX
    assert org.source_id == "1841093982"
    assert org.name == "Нью Мехико"
    assert org.card_url == "https://yandex.ru/maps/org/nyu_mekhiko/1841093982"
    assert org.phones[0].value == "+79692286221"
    assert [w.value for w in org.websites] == ["http://newmexico.su/", "https://dostavka-mexico.ru/"]
    assert org.has_website and org.has_phone


def test_coordinates_lon_lat_order() -> None:
    org = parse_search_page(_load())[0][0]
    assert org.lon == 82.920768 and org.lat == 55.02603  # coordinates = [lon, lat]


def test_socials_and_hours() -> None:
    org = parse_search_page(_load())[0][0]
    labels = {s.label for s in org.socials}
    assert labels == {"whatsapp", "vkontakte"}
    assert org.working_hours is not None
    assert org.working_hours.by_day["Mon"] == [("11:00", "23:00")]
    assert org.working_hours.raw_text == "пн-вт 11:00–23:00"


def test_without_site() -> None:
    org = parse_search_page(_load())[0][1]
    assert not org.has_website and org.has_phone
    assert org.rubrics == ["Кафе"]


def test_parse_state_first_page() -> None:
    # Первая страница выдачи приходит в <script class="state-view"> (stack[0].results), API её не отдаёт.
    from parser_maps.sources.yandex.parse import parse_state

    items = _load()["data"]["items"]
    bounds = [[37.048427, 55.43644866], [38.175903, 56.04690174]]
    state = {"config": {}, "stack": [{"results": {"items": items, "requestBounds": bounds}}]}
    orgs, rb = parse_state(state)
    assert [o.source_id for o in orgs] == [o.source_id for o in parse_search_page(_load())[0]]
    assert orgs[0].raw is not None  # сырой элемент сохраняется для БД
    assert rb == bounds
    assert parse_state({"stack": [{"view": "org"}]}) == ([], None)
