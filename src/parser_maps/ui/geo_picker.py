"""Каскадный выбор географии: страна → регион → населённый пункт с поиском (FR-02)."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parser_maps.geo.repository import GeoRepository, LocalityHit

_TYPES = [("Все типы", None), ("Город", "city"), ("Посёлок", "town"), ("Село", "village")]


class GeoPicker(QWidget):
    localitySelected = Signal(object)  # LocalityHit | None

    def __init__(self, geo: GeoRepository) -> None:
        super().__init__()
        self.geo = geo
        self.selected: LocalityHit | None = None

        self.country = QComboBox()
        self.region = QComboBox()
        self.type_box = QComboBox()
        for title, _ in _TYPES:
            self.type_box.addItem(title)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Начните вводить название города или села…")
        self.results = QListWidget()
        self.results.setMaximumHeight(170)
        self.chosen = QLabel("Пункт не выбран")
        self.chosen.setObjectName("Muted")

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
        code = self.country.currentData()
        self.region.blockSignals(True)
        self.region.clear()
        self.region.addItem("Все регионы", None)
        for r in self.geo.regions(code):
            self.region.addItem(r.name, r.admin1_code)
        self.region.blockSignals(False)
        self._refresh()

    def _refresh(self) -> None:
        code = self.country.currentData()
        admin1 = self.region.currentData()
        type_code = _TYPES[self.type_box.currentIndex()][1]
        query = self.search.text().strip()
        self.results.clear()
        if not query and not admin1:
            # без запроса показываем крупнейшие города страны
            hits = self.geo.search_localities(
                "", country_code=code, types=["city"], min_population=50000, limit=50
            )
        else:
            hits = self.geo.search_localities(
                query,
                country_code=code,
                admin1_code=admin1,
                types=[type_code] if type_code else None,
                limit=100,
            )
        for h in hits:
            label = f"{h.name} · {h.region_name or ''} · {_pop(h.population)}"
            item = QListWidgetItem(label)
            item.setData(256, h)
            self.results.addItem(item)

    def _on_pick(self, item: QListWidgetItem) -> None:
        hit: LocalityHit = item.data(256)
        self.selected = hit
        self.chosen.setText(f"Выбрано: {hit.name} ({hit.region_name or hit.country_code})")
        self.chosen.setObjectName("H2")
        self.localitySelected.emit(hit)


def _pop(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} млн"
    if n >= 1000:
        return f"{n // 1000} тыс."
    return "село" if n == 0 else str(n)
