"""Smoke-тесты интерфейса в offscreen-режиме: конструирование, модель, фильтры."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from parser_maps.core.models import Contact, Organization, SourceName  # noqa: E402
from parser_maps.ui.filters import ResultFilter  # noqa: E402
from parser_maps.ui.table_model import OrganizationsModel  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _org(i: int, *, site: bool, phone: bool) -> Organization:
    return Organization(
        source=SourceName.TWOGIS,
        source_id=str(i),
        name=f"Кафе {i}",
        card_url=f"https://2gis.ru/firm/{i}",
        websites=[Contact(kind="website", value="http://s")] if site else [],
        phones=[Contact(kind="phone", value="+7495")] if phone else [],
    )


def test_model_streaming_and_filter(qapp) -> None:
    model = OrganizationsModel()
    model.upsert_many([_org(0, site=True, phone=True), _org(1, site=False, phone=True)])
    assert model.rowCount() == 2
    # upsert той же организации не создаёт дубля
    model.upsert(_org(0, site=True, phone=True))
    assert model.rowCount() == 2
    model.set_filter(ResultFilter(only_without_site=True))
    assert model.rowCount() == 1
    assert model.org_at(0).source_id == "1"


def test_results_screen_export(qapp, tmp_path) -> None:
    from parser_maps.export.exporter import export_csv

    model = OrganizationsModel()
    model.set_orgs([_org(0, site=False, phone=True), _org(1, site=True, phone=False)])
    model.set_filter(ResultFilter(only_without_site=True))
    path = tmp_path / "x.csv"
    n = export_csv(model.view_orgs(), path)
    assert n == 1  # экспортируется только отфильтрованное


def test_main_window_constructs(qapp, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PARSER_MAPS_HOME", str(tmp_path))
    from parser_maps.app.config import Settings
    from parser_maps.ui.main_window import MainWindow

    settings = Settings(data_dir=tmp_path)
    settings.ensure_dirs()
    win = MainWindow(settings)
    assert win.stack.count() == 4
    # переключение экранов
    win._goto(1)
    assert win.stack.currentIndex() == 1
    win.close()
