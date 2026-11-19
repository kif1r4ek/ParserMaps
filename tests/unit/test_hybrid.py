"""Тесты нормализации и сопоставления Гибрида."""

from __future__ import annotations

from parser_maps.core.models import Contact, Organization, SourceName
from parser_maps.hybrid.matcher import match_organizations, score_pair
from parser_maps.hybrid.normalize import (
    haversine_m,
    norm_domain,
    norm_name,
    norm_phone,
)


def test_norm_name_strips_opf_and_quotes() -> None:
    assert norm_name('ООО «Кафе Пример»') == "кафе пример"
    assert norm_name("Кафе Ёлка") == norm_name("Кафе Елка")


def test_norm_domain() -> None:
    assert norm_domain("https://www.Example.RU/path") == "example.ru"
    assert norm_domain("http://example.ru") == "example.ru"


def test_norm_phone_e164() -> None:
    assert norm_phone("+7 (969) 228-62-21", "RU") == "+79692286221"
    assert norm_phone("8 383 000 00 00", "RU") == "+73830000000"


def test_haversine() -> None:
    # ~111 м между точками с разницей 0.001° по широте
    d = haversine_m(55.0, 37.0, 55.001, 37.0)
    assert 100 < d < 120


def _gis(**kw) -> Organization:
    return Organization(source=SourceName.TWOGIS, source_id=kw.pop("id", "g1"),
                        card_url="https://2gis.ru/firm/1", **kw)


def _ya(**kw) -> Organization:
    return Organization(source=SourceName.YANDEX, source_id=kw.pop("id", "y1"),
                       card_url="https://yandex.ru/maps/org/1", **kw)


def test_score_identical_high() -> None:
    g = _gis(name="Кафе Пример", lat=55.0, lon=37.0,
             phones=[Contact(kind="phone", value="+79990001122")],
             websites=[Contact(kind="website", value="http://example.ru")],
             address="улица Ленина, 5")
    y = _ya(name="Кафе «Пример»", lat=55.0001, lon=37.0001,
            phones=[Contact(kind="phone", value="+7 999 000 11 22")],
            websites=[Contact(kind="website", value="https://www.example.ru")],
            address="ул. Ленина, 5")
    ms = score_pair(g, y)
    assert ms.score > 0.9
    assert ms.components["phone"] == 1.0 and ms.components["site"] == 1.0


def test_chain_same_phone_far_not_matched() -> None:
    # Сетевые филиалы: один телефон, но координаты далеко — не склеиваем (блокинг).
    g = _gis(name="Сеть Кафе", lat=55.00, lon=37.00,
             phones=[Contact(kind="phone", value="+79990001122")])
    y = _ya(name="Сеть Кафе", lat=55.50, lon=37.50,  # ~60 км
            phones=[Contact(kind="phone", value="+79990001122")])
    pairs, only_g, only_y = match_organizations([g], [y])
    assert pairs == []
    assert len(only_g) == 1 and len(only_y) == 1


def test_match_one_to_one() -> None:
    g1 = _gis(id="g1", name="Кафе Один", lat=55.0, lon=37.0,
              phones=[Contact(kind="phone", value="+79990000001")])
    g2 = _gis(id="g2", name="Кафе Два", lat=55.01, lon=37.01,
              phones=[Contact(kind="phone", value="+79990000002")])
    y1 = _ya(id="y1", name="Кафе Один", lat=55.00005, lon=37.00005,
             phones=[Contact(kind="phone", value="+79990000001")])
    y3 = _ya(id="y3", name="Кафе Три", lat=59.0, lon=30.0,
             phones=[Contact(kind="phone", value="+79990000003")])
    pairs, only_g, only_y = match_organizations([g1, g2], [y1, y3])
    assert len(pairs) == 1
    assert pairs[0].gis.source_id == "g1" and pairs[0].yandex.source_id == "y1"
    assert {o.source_id for o in only_g} == {"g2"}
    assert {o.source_id for o in only_y} == {"y3"}


def test_no_coords_matches_by_name_and_phone() -> None:
    g = _gis(name="Кафе Пример", phones=[Contact(kind="phone", value="+79990001122")])
    y = _ya(name="Кафе Пример", phones=[Contact(kind="phone", value="+79990001122")])
    pairs, _, _ = match_organizations([g], [y])
    assert len(pairs) == 1


def test_build_hybrid_rows_statuses() -> None:
    from parser_maps.hybrid.runner import build_hybrid_rows

    g1 = _gis(id="g1", name="Кафе Один", lat=55.0, lon=37.0,
              phones=[Contact(kind="phone", value="+79990000001")],
              websites=[Contact(kind="website", value="http://one.ru")])
    y1 = _ya(id="y1", name="Кафе Один", lat=55.00005, lon=37.00005,
             phones=[Contact(kind="phone", value="+79990000001")])  # без сайта → расхождение site_presence
    g2 = _gis(id="g2", name="Только в 2ГИС", lat=55.1, lon=37.1,
              phones=[Contact(kind="phone", value="+79990000009")])
    rows = build_hybrid_rows([g1, g2], [y1])
    by_status = {r.status for r in rows}
    assert by_status == {"both", "2gis"}
    both = next(r for r in rows if r.status == "both")
    assert "site_presence" in both.diffs
    assert both.site("2gis") == "http://one.ru" and both.site("yandex") == ""
