"""Привязка пункта к проекту 2GIS и фильтр выдачи по населённому пункту (без сети)."""

from __future__ import annotations

from parser_maps.sources.twogis.locality import (
    ProjectCache,
    TwoGisProject,
    coords_url,
    domain_for,
    item_in_locality,
    project_from_url,
)

# Колывань (рп., Новосибирская обл.) — входит в проект 2GIS novosibirsk
KOLYVAN = (55.307, 82.738)


def _item(adm: list[tuple[str, str]], lat: float, lon: float) -> dict:
    return {"adm_div": [{"type": t, "name": n} for t, n in adm], "point": {"lat": lat, "lon": lon}}


def test_project_from_redirect_url() -> None:
    p = project_from_url("https://2gis.ru/novosibirsk?m=82.738%2C55.307%2F13")
    assert p == TwoGisProject("ru", "novosibirsk")
    assert project_from_url("https://2gis.kz/almaty") == TwoGisProject("kz", "almaty")
    assert project_from_url("https://2gis.ru/?m=82.7%2C55.3%2F13") is None  # ещё не перенаправило
    assert project_from_url("https://2gis.ru/firm/123") is None
    assert project_from_url("https://yandex.ru/maps") is None


def test_domain_and_coords_url() -> None:
    assert domain_for("KZ") == "kz" and domain_for("BY") == "by" and domain_for("RU") == "ru"
    assert coords_url("ru", *KOLYVAN) == "https://2gis.ru/?m=82.73800%2C55.30700%2F13"


def test_item_in_locality_by_adm_div() -> None:
    lat, lon = KOLYVAN
    inside = _item([("region", "Новосибирская область"), ("district_area", "Колыванский район"),
                    ("settlement", "рп. Колывань")], 55.31, 82.74)
    assert item_in_locality(inside, name="Колывань", lat=lat, lon=lon)
    # Другой пункт того же района — не берём, даже если «Колыванский район» совпадает по корню
    other = _item([("district_area", "Колыванский район"), ("settlement", "с. Вьюны")], 55.36, 82.80)
    assert not item_in_locality(other, name="Колывань", lat=lat, lon=lon)
    # Город проекта — не Колывань
    city = _item([("city", "Новосибирск"), ("district", "Центральный район")], 55.03, 82.92)
    assert not item_in_locality(city, name="Колывань", lat=lat, lon=lon)


def test_item_in_locality_normalizes_yo() -> None:
    item = _item([("settlement", "пгт Берёзовка")], 0, 0)
    assert item_in_locality(item, name="Березовка", lat=None, lon=None)


def test_item_in_locality_fallback_by_distance() -> None:
    lat, lon = KOLYVAN
    near = _item([("region", "Новосибирская область")], 55.315, 82.745)  # без пункта, ~1 км
    far = _item([("region", "Новосибирская область")], 55.03, 82.92)  # ~33 км
    assert item_in_locality(near, name="Колывань", lat=lat, lon=lon)
    assert not item_in_locality(far, name="Колывань", lat=lat, lon=lon)


def test_project_cache_roundtrip(tmp_path) -> None:
    path = tmp_path / "projects.json"
    key = ProjectCache.key("RU", *KOLYVAN)
    ProjectCache(path).set(key, TwoGisProject("ru", "novosibirsk"))
    assert ProjectCache(path).get(key) == TwoGisProject("ru", "novosibirsk")
    assert ProjectCache(path).get("RU:0.000,0.000") is None
