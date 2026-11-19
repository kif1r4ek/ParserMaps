"""Тесты экспорта в CSV и XLSX."""

from __future__ import annotations

import csv
import zipfile

from parser_maps.core.models import Contact, Organization, SourceName, WorkingHours
from parser_maps.export.columns import DEFAULT_KEYS, row_values
from parser_maps.export.exporter import export_csv, export_xlsx


def _orgs() -> list[Organization]:
    return [
        Organization(
            source=SourceName.TWOGIS,
            source_id="1",
            name="Кафе Один",
            card_url="https://2gis.ru/firm/1",
            address="ул. А, 1",
            phones=[Contact(kind="phone", value="+74950000001"), Contact(kind="phone", value="+74950000002")],
            websites=[Contact(kind="website", value="http://one.ru")],
            working_hours=WorkingHours(by_day={"Mon": [("11:00", "22:00")]}),
            enriched=True,
        ),
        Organization(
            source=SourceName.TWOGIS,
            source_id="2",
            name="Кафе Два",
            card_url="https://2gis.ru/firm/2",
            enriched=True,
        ),
    ]


def test_row_values_formatting() -> None:
    row = dict(zip(DEFAULT_KEYS, row_values(_orgs()[0], DEFAULT_KEYS), strict=True))
    assert row["name"] == "Кафе Один"
    assert row["phones"] == "+74950000001, +74950000002"
    assert row["has_website"] == "да"
    assert "Пн 11:00–22:00" in row["hours"]


def test_export_csv(tmp_path) -> None:
    path = tmp_path / "out.csv"
    n = export_csv(_orgs(), path)
    assert n == 2
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter=";"))
    assert rows[0][0] == "Название"
    assert rows[1][0] == "Кафе Один"
    assert rows[2][5] == "нет"  # has_website второй организации


def test_export_xlsx(tmp_path) -> None:
    path = tmp_path / "out.xlsx"
    n = export_xlsx(_orgs(), path)
    assert n == 2
    # xlsx — это zip; проверяем, что файл валидный и непустой
    assert zipfile.is_zipfile(path)
    with zipfile.ZipFile(path) as z:
        assert any(name.endswith("sheet1.xml") for name in z.namelist())


def test_export_selected_columns(tmp_path) -> None:
    path = tmp_path / "sel.csv"
    export_csv(_orgs(), path, keys=["name", "phones"])
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter=";"))
    assert rows[0] == ["Название", "Телефоны"]
    assert len(rows[1]) == 2
