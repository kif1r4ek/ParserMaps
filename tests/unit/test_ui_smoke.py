"""Smoke-тесты интерфейса в offscreen-режиме: конструирование, модель, фильтры."""

from __future__ import annotations

import os
import time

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


@pytest.fixture
def window_settings(tmp_path, monkeypatch):
    from test_geo_areas import _geo

    from parser_maps.app.config import Settings

    _geo(tmp_path)
    monkeypatch.setattr("parser_maps.ui.main_window._geo_path", lambda settings: settings.geo_db_path)
    settings = Settings(data_dir=tmp_path)
    settings.ensure_dirs()
    return settings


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


def test_main_window_constructs(qapp, window_settings) -> None:
    from parser_maps.ui.main_window import MainWindow

    win = MainWindow(window_settings)
    assert win.stack.count() == 5
    # переключение экранов
    win._goto(1)
    assert win.stack.currentIndex() == 1
    win.close()


class _StubService:
    """Подмена JobService: фиксирует команды, движок не запускает."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.running = True

    def pause(self) -> None:
        self.calls.append("pause")

    def resume(self) -> None:
        self.calls.append("resume")

    def stop(self) -> None:
        self.calls.append("stop")

    def shutdown(self) -> None:
        self.calls.append("shutdown")


def test_job_controls_on_results_screen(qapp, window_settings) -> None:
    from parser_maps.ui.main_window import MainWindow

    win = MainWindow(window_settings)
    res, par = win.results.controls, win.parsing.controls
    # без задачи кнопки на «Результатах» скрыты, на «Парсинге» — неактивны
    assert res.stop_btn.isHidden() and not par.stop_btn.isEnabled()

    stub = _StubService()
    win.job_service = stub  # type: ignore[assignment]
    win._set_job_state(running=True)
    assert not res.stop_btn.isHidden() and res.stop_btn.isEnabled()
    assert not win.parsing.start_btn.isEnabled()

    res.pause_btn.click()  # пауза с экрана «Результаты»…
    assert stub.calls == ["pause"]
    assert par.pause_btn.text() == "Продолжить" == res.pause_btn.text()  # …видна и на «Парсинге»
    par.pause_btn.click()  # продолжить — с другого экрана
    assert stub.calls == ["pause", "resume"]
    assert res.pause_btn.text() == "Пауза"

    res.stop_btn.click()
    res.stop_btn.click()  # повторное нажатие не шлёт второй стоп
    assert stub.calls == ["pause", "resume", "stop"]
    assert not res.stop_btn.isEnabled() and not par.pause_btn.isEnabled()
    assert "Останавливаю" in res.status.text()

    stub.running = False
    win._on_finished(1)
    assert res.stop_btn.isHidden() and win.parsing.start_btn.isEnabled()
    assert res.status.text().startswith("Остановлено") and par.status.text().startswith("Остановлено")
    win.close()


def _wait_for(qapp, predicate):
    deadline = time.monotonic() + 3
    while not predicate():
        assert time.monotonic() < deadline
        qapp.processEvents()
        time.sleep(0.001)


def test_geo_picker_districts(qapp, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from test_geo_areas import CITY_ID, _geo  # тесты импортируются как модули верхнего уровня

    from parser_maps.ui.geo_picker import GeoPicker

    picker = GeoPicker(_geo(tmp_path))
    picker.search.setText("Новосибирск")
    _wait_for(qapp, lambda: not picker._search_running)
    assert picker.results.item(0).text() == "Вся страна · Россия"
    item = picker.results.item(1)
    assert item.data(256).id == CITY_ID
    picker._on_pick(item)
    assert not picker._district_box.isHidden() and picker.district_list.count() == 2
    assert picker.selected_districts() is None  # все выбраны = весь город
    picker.district_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert not picker.all_districts.isChecked()
    assert [d.name for d in picker.selected_districts() or []] == ["Центральный район"]
    picker.all_districts.setChecked(True)  # из частичного выбора — снова все
    assert picker.selected_districts() is None
    picker.all_districts.setChecked(False)
    assert picker.selected_districts() == []  # ничего не выбрано — экран не даст запустить


def test_hover_animation_preserves_clicks(qapp, window_settings) -> None:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtTest import QTest

    from parser_maps.ui.main_window import MainWindow
    from parser_maps.ui.motion import _HoverGlow

    win = MainWindow(window_settings)
    win.show()
    button = win.parsing.start_btn
    glow = button.findChild(_HoverGlow)
    assert glow is not None and glow.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    qapp.sendEvent(button, QEvent(QEvent.Type.Enter))
    QTest.qWait(220)
    assert glow.amount > 0.9
    clicked = []
    button.clicked.connect(lambda: clicked.append(True))
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert clicked == [True]
    qapp.sendEvent(button, QEvent(QEvent.Type.Leave))
    QTest.qWait(220)
    assert glow.amount < 0.1
    win.close()


def test_spinbox_arrow_leaves_value_unselected(qapp) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QStyle, QStyleOptionSpinBox

    from parser_maps.ui.widgets import StepSpinBox

    spin = StepSpinBox()
    spin.setSingleStep(50)
    spin.show()
    try:
        editor = spin.lineEdit()
        for arrow, value in ((QStyle.SubControl.SC_SpinBoxUp, 50), (QStyle.SubControl.SC_SpinBoxDown, 0)):
            option = QStyleOptionSpinBox()
            spin.initStyleOption(option)
            rect = spin.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option, arrow, spin)
            QTest.mouseClick(spin, Qt.MouseButton.LeftButton, pos=rect.center())
            assert spin.value() == value
            assert not editor.hasSelectedText()

        QTest.keyClick(editor, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        assert editor.selectedText() == "0"
    finally:
        spin.close()


def test_city_input_discards_superseded_search(qapp, tmp_path, monkeypatch) -> None:
    from threading import Event

    from test_geo_areas import _geo

    from parser_maps.ui.geo_picker import GeoPicker

    geo = _geo(tmp_path)
    picker = GeoPicker(geo)
    _wait_for(qapp, lambda: not picker._search_running)
    old_item = picker.results.item(1)
    started, release = Event(), Event()
    queries = []
    original = geo.search_localities

    def slow_search(query, **kwargs):
        queries.append(query)
        if query == "Н":
            started.set()
            assert release.wait(3)
        return original(query, **kwargs)

    monkeypatch.setattr(geo, "search_localities", slow_search)
    picker.search.setText("Н")
    try:
        _wait_for(qapp, started.is_set)
        picker.search.setText("Но")
        picker.search.setText("Нет такого города")
        picker._on_pick(old_item)
        assert picker.search.text() == "Нет такого города" and picker.selected is None
    finally:
        release.set()
    _wait_for(qapp, lambda: not picker._search_running)
    assert queries == ["Н", "Нет такого города"]
    assert picker.results.count() == 1
    assert picker.results.item(0).text() == "Вся страна · Россия"


@pytest.mark.parametrize("source", [SourceName.TWOGIS, SourceName.YANDEX])
def test_result_contacts_open_and_copy(qapp, monkeypatch, source) -> None:
    from unittest.mock import Mock

    from PySide6.QtCore import QPoint, Qt, QUrl
    from PySide6.QtGui import QDesktopServices, QImage, QTextCursor, QTextDocument
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QToolTip

    from parser_maps.ui.screens.results import ResultsScreen

    phone = "+7 (900) 555-00-00"
    email = "hello+test@example.com"
    site = "https://www.example.com/catalog/very-long-product-name?q=%26&lang=ru"
    telegram = "t.me/example"
    instagram = "https://www.instagram.com/_u/example_cafe/?igsh=very-long-identifier"
    whatsapp = "whatsapp://send?phone=%2B79005550000&text=Hello%20%26%20welcome"
    unsafe = "file:///C:/example.txt"
    org = _org(1, site=False, phone=False)
    org.source = source
    org.phones = [Contact(kind="phone", value=phone)]
    org.emails = [Contact(kind="email", value=email)]
    org.websites = [Contact(kind="website", value=site)]
    org.socials = [
        Contact(kind="social", value=telegram, label="telegram"),
        Contact(kind="social", value=instagram),
        Contact(kind="social", value=whatsapp, label="whatsapp"),
        Contact(kind="social", value=unsafe),
    ]
    model = OrganizationsModel()
    screen = ResultsScreen(model)
    screen.resize(1200, 730)
    screen.show()
    try:
        opened = []
        feedback = []
        clipboard = Mock()
        monkeypatch.setattr(QApplication, "clipboard", lambda: clipboard)
        monkeypatch.setattr(QToolTip, "showText", lambda _position, text, _widget: feedback.append(text))
        monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(bytes(url.toEncoded())))
        model.set_orgs([org])
        screen.table.selectRow(0)
        qapp.processEvents()
        document = screen.detail.document()
        image = document.resource(QTextDocument.ResourceType.ImageResource, QUrl("copy-icon"))
        assert isinstance(image, QImage) and not image.isNull()
        shown = document.toPlainText()
        assert "example.com/catalog/…" in shown and "very-long-product-name" not in shown
        assert "Telegram · @example" in shown
        assert "Instagram · @example_cafe" in shown and "igsh" not in shown
        assert "WhatsApp · +79005550000" in shown
        copies, links = [], []
        icon_positions = []
        block = document.begin()
        while block.isValid():
            fragments = block.begin()
            while not fragments.atEnd():
                fragment = fragments.fragment()
                fmt = fragment.charFormat()
                if fmt.isImageFormat():
                    copies.append(QUrl(fmt.anchorHref()))
                    icon_positions.append(fragment.position())
                elif fmt.isAnchor():
                    links.append(QUrl(fmt.anchorHref()))
                fragments += 1
            block = block.next()

        assert len(icon_positions) == 2
        assert screen.detail.focusPolicy() == Qt.FocusPolicy.TabFocus
        cursor = QTextCursor(document)
        for icon_pos, value in zip(icon_positions, (site, email), strict=True):
            cursor.setPosition(icon_pos)
            rect = screen.detail.cursorRect(cursor)
            position = QPoint(rect.left() + 7, rect.bottom() - 6)
            assert screen.detail.anchorAt(position).startswith("parsermaps-copy:")
            screen.detail.setFocus(Qt.FocusReason.TabFocusReason)
            QTest.mouseClick(screen.detail.viewport(), Qt.MouseButton.LeftButton, pos=position)
            assert not screen.detail.hasFocus()
            clipboard.setText.assert_called_with(value)
        assert feedback == ["Скопировано", "Скопировано"]
        assert len(copies) == 2
        for url in links:
            screen.detail.anchorClicked.emit(url)
        assert opened == [
            site.encode(),
            b"mailto:hello+test@example.com",
            b"https://t.me/example",
            instagram.encode(),
            b"https://wa.me/79005550000?text=Hello%20%26%20welcome",
            b"https://2gis.ru/firm/1",
        ]
    finally:
        screen.close()


def test_niche_picker_and_whole_country_job(qapp, tmp_path) -> None:
    from PySide6.QtCore import QModelIndex
    from PySide6.QtWidgets import QPushButton
    from test_geo_areas import _geo

    from parser_maps.core.models import Mode
    from parser_maps.ui.screens.parsing import ParsingScreen

    screen = ParsingScreen(_geo(tmp_path))
    screen.show()
    try:
        browse = next(
            btn for btn in screen.findChildren(QPushButton) if btn.text() == "Выбрать нишу из списка"
        )
        screen._set_mode(Mode.YANDEX)
        browse.click()
        dialog = screen._niche_picker
        assert dialog is not None and dialog.isVisible() and dialog.sources.currentIndex() == 1
        model = dialog.tree.model()
        group = model.index(0, 0)
        dialog.tree.setCurrentIndex(group)
        assert not dialog.choose.isEnabled()
        dialog.tree.expand(group)
        assert model.rowCount(group) > 0
        dialog.search.setText("СТОМАТОЛОГИЧЕСКАЯ КЛИНИКА")
        collapsed = next(btn for btn in dialog.findChildren(QPushButton) if btn.text() == "Свернуть")
        collapsed.click()
        assert not dialog.isVisible()
        browse.click()
        assert dialog.search.text() == "СТОМАТОЛОГИЧЕСКАЯ КЛИНИКА"

        parent = QModelIndex()
        while model.rowCount(parent):
            parent = model.index(0, 0, parent)
        assert parent.data() == "Стоматологическая клиника"
        dialog.tree.setCurrentIndex(parent)
        assert dialog.choose.isEnabled()
        dialog.choose.click()
        assert not dialog.isVisible()
        assert screen.niche.text() == "Стоматологическая клиника"

        _wait_for(qapp, lambda: not screen.geo_picker._search_running)
        screen.geo_picker._on_pick(screen.geo_picker.results.item(0))
        assert screen.geo_picker._district_box.isHidden()
        screen.limit.setValue(37)
        jobs = []
        screen.startRequested.connect(lambda spec, source, _: jobs.append((spec, source)))
        screen.start_btn.click()
        spec, source = jobs[0]
        assert spec.query == screen.niche.text() and spec.max_items == 37
        assert spec.place.whole_country and spec.city_path == "country:RU" and source == "yandex"
    finally:
        screen.close()


def test_processed_lead_checkbox_and_bulk_reset_persist(qapp, tmp_path) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from parser_maps.storage.db import Database
    from parser_maps.ui.screens.results import ResultsScreen

    database = Database(tmp_path / "leads.sqlite")
    model = OrganizationsModel(database)
    lead = _org(1, site=False, phone=True)
    other = _org(2, site=True, phone=True)
    elsewhere = _org(3, site=True, phone=True)
    model.set_orgs([lead, other, elsewhere])
    screen = ResultsScreen(model)
    screen.show()
    try:
        qapp.processEvents()
        state = Qt.ItemDataRole.CheckStateRole
        assert [model.headerData(i, Qt.Orientation.Horizontal) for i in range(2)] == [
            "Обработан Лид", "Название",
        ]
        rect = screen.table.visualRect(model.index(0, 0))
        click = QPoint(rect.left() + 8, rect.center().y())
        assert model.index(0, 0).data(state) == Qt.CheckState.Unchecked
        assert not screen.btn_clear_processed.isEnabled()
        QTest.mouseClick(screen.table.viewport(), Qt.MouseButton.LeftButton, pos=click)
        assert model.index(0, 0).data(state) == Qt.CheckState.Checked

        assert screen.btn_clear_processed.isEnabled()
        model.setData(model.index(1, 0), Qt.CheckState.Checked, state)
        model.setData(model.index(2, 0), Qt.CheckState.Checked, state)
        model.upsert(_org(1, site=False, phone=False))
        assert model.index(0, 0).data(state) == Qt.CheckState.Checked
        fresh = OrganizationsModel(Database(tmp_path / "leads.sqlite"))
        fresh.set_orgs([lead])
        assert fresh.index(0, 0).data(state) == Qt.CheckState.Checked

        model.set_orgs([lead, other])
        model.set_filter(ResultFilter(only_without_site=True))
        assert model.rowCount() == 1
        screen.btn_clear_processed.click()
        assert model.index(0, 0).data(state) == Qt.CheckState.Unchecked
        assert not screen.btn_clear_processed.isEnabled()

        reopened = OrganizationsModel(Database(tmp_path / "leads.sqlite"))
        reopened.set_orgs([lead, other, elsewhere])
        assert [reopened.index(i, 0).data(state) for i in range(3)] == [
            Qt.CheckState.Unchecked, Qt.CheckState.Unchecked, Qt.CheckState.Checked,
        ]
    finally:
        screen.close()


def test_hybrid_row_opens_both_source_cards(qapp) -> None:
    from PySide6.QtCore import QEvent, Qt, QUrl
    from PySide6.QtGui import QImage, QTextDocument
    from PySide6.QtTest import QTest

    from parser_maps.core.events import HybridReady
    from parser_maps.core.models import WorkingHours
    from parser_maps.hybrid.runner import HybridRow
    from parser_maps.ui.screens.hybrid import HybridScreen

    gis = _org(1, site=True, phone=True)
    gis.address = "Адрес карточки 2ГИС"
    gis.emails = [Contact(kind="email", value="gis@example.test")]
    gis.working_hours = WorkingHours(around_the_clock=True)
    yandex = _org(2, site=False, phone=False)
    yandex.source = SourceName.YANDEX
    yandex.address = "Адрес карточки Яндекса"
    yandex.socials = [Contact(kind="social", value="https://t.me/example", label="telegram")]
    yandex.description = "Описание из Яндекс Карт"
    screen = HybridScreen()
    screen.resize(1180, 740)
    screen.show()
    try:
        screen.set_result(HybridReady(
            rows=[HybridRow(gis.name, True, True, gis, yandex), HybridRow(gis.name, True, False, gis)],
            matched=1, only_2gis=1,
        ))
        qapp.processEvents()
        assert screen._details.isHidden()
        for row in (0, 1):
            rect = screen.table.visualRect(screen.model.index(row, 0))
            QTest.mouseClick(screen.table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
            assert not screen._details.isHidden()
            assert "gis@example.test" in screen.gis_card.toPlainText()
            assert "круглосуточно" in screen.gis_card.toPlainText()
            image = screen.gis_card.document().resource(
                QTextDocument.ResourceType.ImageResource, QUrl("copy-icon")
            )
            assert isinstance(image, QImage) and not image.isNull()
            if row == 0:
                assert gis.address in screen.gis_card.toPlainText()
                assert yandex.address in screen.yandex_card.toPlainText()
                assert "Описание из Яндекс Карт" in screen.yandex_card.toPlainText()
                assert "Telegram · @example" in screen.yandex_card.toPlainText()
            else:
                assert not screen.yandex_card.toPlainText()
                assert screen.yandex_card.placeholderText() == "Нет карточки"

        screen.chip_both.setChecked(True)
        assert screen._details.isHidden()
    finally:
        screen.close()
        screen.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_hybrid_history_reopens_saved_pairs(qapp, window_settings, monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from PySide6.QtCore import QEvent

    from parser_maps.core.hybrid_coordinator import HybridCoordinator
    from parser_maps.core.job import JobSpec
    from parser_maps.core.models import Mode
    from parser_maps.storage.db import Database
    from parser_maps.ui.main_window import MainWindow

    settings = window_settings
    db = Database(settings.db_path)
    gis = _org(1, site=True, phone=True)
    gis.address = "ул. Парковая, 7"
    yandex = gis.model_copy(update={
        "source": SourceName.YANDEX,
        "card_url": "https://yandex.ru/maps/org/example/1/",
        "description": "Описание из Яндекс Карт",
    })
    only_gis = _org(2, site=False, phone=False)
    only_gis.name = "Магазин 2ГИС"
    coordinator = HybridCoordinator(settings, SimpleNamespace(size=2), db)

    async def source_orgs(_spec, source):
        return [gis, only_gis] if source == "2gis" else [yandex]

    monkeypatch.setattr(coordinator, "_source_orgs", source_orgs)
    result = asyncio.run(coordinator.run(JobSpec(mode=Mode.HYBRID, query="кафе", city_path="moscow")))
    assert (result.matched, result.only_2gis, result.only_yandex) == (1, 1, 0)
    assert result.rows[0].score is not None
    db.engine.dispose()

    window = MainWindow(settings)
    try:
        assert window.history.table.rowCount() == 1
        assert window.history.table.item(0, 1).text() == "Гибрид"
        assert window.history.table.item(0, 5).text() == "2"
        window.history.table.selectRow(0)
        window.history.open_btn.click()
        assert window.stack.currentWidget() is window.hybrid
        reopened = window.hybrid.model.row_at(0)
        assert reopened == result.rows[0]
        window.hybrid.table.selectRow(0)
        assert gis.address in window.hybrid.gis_card.toPlainText()
        assert yandex.description in window.hybrid.yandex_card.toPlainText()
    finally:
        _wait_for(qapp, lambda: not window.parsing.geo_picker._search_running)
        window.close()
        window.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
