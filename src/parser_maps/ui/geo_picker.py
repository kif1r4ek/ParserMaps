"""Каскадный выбор географии: страна → регион → населённый пункт → районы (FR-02).

Районы (границы OSM) есть у крупных городов; по умолчанию выбраны все — тогда ищем по всему пункту.
"""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import QObject, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parser_maps.geo.repository import CountryHit, DistrictInfo, GeoRepository, LocalityHit
from parser_maps.ui.widgets import ThemedComboBox

_TYPES = [("Все типы", None), ("Город", "city"), ("Посёлок", "town"), ("Село", "village")]


class _SearchSignals(QObject):
    finished = Signal(int, object)  # версия запроса, list[LocalityHit] | None при ошибке


class GeoPicker(QWidget):
    placeSelected = Signal(object)  # LocalityHit | CountryHit | None

    def __init__(self, geo: GeoRepository) -> None:
        super().__init__()
        self.geo = geo
        self.selected: LocalityHit | CountryHit | None = None

        self._search_version = 0
        self._search_running = False
        self._search_signals = _SearchSignals()
        self._search_signals.finished.connect(self._show_results, Qt.ConnectionType.QueuedConnection)

        self.country = ThemedComboBox()
        self.region = ThemedComboBox()
        self.type_box = ThemedComboBox()
        for title, _ in _TYPES:
            self.type_box.addItem(title)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Начните вводить название города или села…")
        self.results = QListWidget()
        self.results.setMouseTracking(True)
        self.results.setUniformItemSizes(True)
        self.results.setMaximumHeight(170)
        self.results.setMinimumHeight(105)
        self.chosen = QLabel("Пункт не выбран")
        self.chosen.setObjectName("Muted")

        # районы выбранного пункта (если есть границы OSM)
        self.all_districts = QCheckBox("Все районы")
        self.all_districts.setChecked(True)
        self.all_districts.toggled.connect(self._on_all_toggled)
        self.district_list = QListWidget()
        self.district_list.setMouseTracking(True)
        self.district_list.setObjectName("DistrictList")
        self.district_list.setMaximumHeight(150)
        self.district_list.setMinimumHeight(120)
        self.district_list.itemChanged.connect(self._on_district_changed)
        self.district_hint = QLabel("")
        self.district_hint.setObjectName("Muted")
        osm = QLabel("границы © участники OpenStreetMap")
        osm.setObjectName("Muted")
        self._district_box = QWidget()
        dbox = QVBoxLayout(self._district_box)
        dbox.setContentsMargins(0, 4, 0, 0)
        drow = QHBoxLayout()
        drow.addWidget(self.all_districts)
        drow.addWidget(self.district_hint, 1)
        drow.addWidget(osm)
        dbox.addLayout(drow)
        dbox.addWidget(self.district_list)
        self._district_box.hide()
        self._syncing = False

        row = QHBoxLayout()
        row.addWidget(QLabel("Страна:"))
        row.addWidget(self.country, 2)
        row.addWidget(QLabel("Регион:"))
        row.addWidget(self.region, 3)
        row.addWidget(QLabel("Тип:"))
        row.addWidget(self.type_box, 2)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row)
        lay.addWidget(self.search)
        lay.addWidget(self.results)
        lay.addWidget(self.chosen)
        lay.addWidget(self._district_box)

        self._load_countries()
        self.country.currentIndexChanged.connect(self._on_country)
        self.region.currentIndexChanged.connect(self._refresh)
        self.type_box.currentIndexChanged.connect(self._refresh)
        self.search.textChanged.connect(self._refresh)
        self.results.itemClicked.connect(self._on_pick)

    def _load_countries(self) -> None:
        self.country.blockSignals(True)
        for c in self.geo.countries():
            self.country.addItem(c.name, c.code)
        self.country.blockSignals(False)
        if self.country.count():
            self._on_country()

    def _on_country(self) -> None:
        if self.selected is not None:
            self.selected = None
            self.chosen.setText("Пункт не выбран")
            self._load_districts(None)
            self.placeSelected.emit(None)
        code = self.country.currentData()
        self.region.blockSignals(True)
        self.region.clear()
        self.region.addItem("Все регионы", None)
        for r in self.geo.regions(code):
            self.region.addItem(r.name, r.admin1_code)
        self.region.blockSignals(False)
        self._refresh()

    def _refresh(self) -> None:
        self._search_version += 1
        if not self._search_running:
            self._start_search()

    def _start_search(self) -> None:
        # Снимок параметров на UI-потоке. Пока поиск выполняется, запоминаем только последний ввод.
        version = self._search_version
        code = self.country.currentData()
        admin1 = self.region.currentData()
        type_code = _TYPES[self.type_box.currentIndex()][1]
        query = self.search.text().strip()
        popular = not (query or admin1 or type_code)
        types = ["city"] if popular else [type_code] if type_code else None
        geo, signals = self.geo, self._search_signals

        def search() -> None:
            try:
                hits = geo.search_localities(
                    query, country_code=code, admin1_code=admin1, types=types,
                    min_population=50000 if popular else 0, limit=50 if popular else 100,
                )
            except Exception:
                logger.exception("Ошибка поиска в справочнике географии")
                signals.finished.emit(version, None)
            else:
                signals.finished.emit(version, hits)

        self._search_running = True
        QThreadPool.globalInstance().start(search)

    @Slot(int, object)
    def _show_results(self, version: int, hits: list[LocalityHit] | None) -> None:
        if version != self._search_version:
            self._start_search()
            return
        self._search_running = False
        self.results.clear()
        code = self.country.currentData()
        if code:
            country = CountryHit(code, self.country.currentText())
            item = QListWidgetItem(f"Вся страна · {country.name}")
            item.setData(Qt.ItemDataRole.UserRole, country)
            self.results.addItem(item)
        if hits is None:
            message = QListWidgetItem("Не удалось прочитать справочник")
            message.setFlags(Qt.ItemFlag.NoItemFlags)
            self.results.addItem(message)
            return
        for h in hits:
            label = f"{h.name} · {h.region_name or ''} · {_pop(h.population)}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, h)
            self.results.addItem(item)

    def _on_pick(self, item: QListWidgetItem) -> None:
        if self._search_running or item.data(Qt.ItemDataRole.UserRole) is None:
            return
        hit: LocalityHit | CountryHit = item.data(Qt.ItemDataRole.UserRole)
        self.selected = hit
        if isinstance(hit, CountryHit):
            self.chosen.setText(f"Выбрано: вся страна · {hit.name}")
            self._load_districts(None)
        else:
            self.chosen.setText(f"Выбрано: {hit.name} ({hit.region_name or hit.country_code})")
            self._load_districts(hit)
        self.chosen.setObjectName("H2")
        self.placeSelected.emit(hit)

    # --- районы ---
    def _load_districts(self, hit: LocalityHit | None) -> None:
        self._syncing = True
        self.district_list.clear()
        districts = self.geo.districts(hit.id) if hit else []
        for d in districts:
            item = QListWidgetItem(d.name)
            item.setData(256, d)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.district_list.addItem(item)
        self.all_districts.setChecked(True)
        self._syncing = False
        self._district_box.setVisible(self.district_list.count() > 0)
        self._update_district_hint()

    def _items(self) -> list[QListWidgetItem]:
        return [self.district_list.item(i) for i in range(self.district_list.count())]

    def _on_all_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self._syncing = True
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for item in self._items():
            item.setCheckState(state)
        self._syncing = False
        self._update_district_hint()

    def _on_district_changed(self, _item: QListWidgetItem) -> None:
        if self._syncing:
            return
        self._syncing = True
        self.all_districts.setChecked(all(i.checkState() == Qt.CheckState.Checked for i in self._items()))
        self._syncing = False
        self._update_district_hint()

    def _update_district_hint(self) -> None:
        total = self.district_list.count()
        n = sum(1 for i in self._items() if i.checkState() == Qt.CheckState.Checked)
        self.district_hint.setText(f"выбрано {n} из {total}" if total else "")

    def selected_districts(self) -> list[DistrictInfo] | None:
        """Выбранные районы; None — весь пункт (все районы или районов нет)."""
        items = self._items()
        chosen = [i.data(256) for i in items if i.checkState() == Qt.CheckState.Checked]
        if not items or len(chosen) == len(items):
            return None
        return chosen


def _pop(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} млн"
    if n >= 1000:
        return f"{n // 1000} тыс."
    return "село" if n == 0 else str(n)
