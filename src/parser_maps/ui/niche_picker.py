"""Встроенные деревья рубрик 2ГИС и Яндекс Карт для выбора поискового запроса."""

from __future__ import annotations

import json
from functools import cache
from typing import NotRequired, TypedDict

from PySide6.QtCore import QModelIndex, QRegularExpression, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabBar,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from parser_maps.app.resources import resource_dir
from parser_maps.geo.db import search_key

_SOURCES = ("2gis", "yandex")
_NAME_KEY = Qt.ItemDataRole.UserRole


class Rubric(TypedDict):
    name: str
    children: NotRequired[list[Rubric]]


@cache
def _catalog() -> dict[str, list[Rubric]]:
    return json.loads((resource_dir() / "data" / "niches.json").read_text(encoding="utf-8"))


class NichePicker(QDialog):
    queryPicked = Signal(str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("NichePicker")
        self.setWindowTitle("Выбор ниши")
        self.setMinimumSize(430, 390)
        self.resize(600, 560)
        self._models: dict[str, QStandardItemModel] = {}

        self.sources = QTabBar()
        self.sources.setObjectName("NicheSources")
        self.sources.setDrawBase(False)
        self.sources.addTab("2ГИС")
        self.sources.addTab("Яндекс Карты")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Найти рубрику…")
        self.search.setClearButtonEnabled(True)
        self.tree = QTreeView()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setMouseTracking(True)
        self.tree.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.empty = QLabel("Рубрики не найдены")
        self.empty.setObjectName("Muted")
        self.empty.hide()

        self._filter = QSortFilterProxyModel(self)
        self._filter.setFilterRole(_NAME_KEY)
        self._filter.setRecursiveFilteringEnabled(True)
        self._filter.setAutoAcceptChildRows(True)
        self.tree.setModel(self._filter)

        minimize = QPushButton("Свернуть")
        minimize.setAutoDefault(False)
        minimize.clicked.connect(self.hide)
        close = QPushButton("Закрыть")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        self.choose = QPushButton("Выбрать")
        self.choose.setObjectName("Primary")
        self.choose.setDefault(True)
        self.choose.setEnabled(False)
        self.choose.clicked.connect(self._accept_current)

        footer = QHBoxLayout()
        footer.addWidget(minimize)
        footer.addStretch()
        footer.addWidget(close)
        footer.addWidget(self.choose)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)
        layout.addWidget(self.sources)
        layout.addWidget(self.search)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.empty)
        layout.addLayout(footer)

        self.sources.currentChanged.connect(self._set_catalog)
        self.search.textChanged.connect(self._apply_filter)
        self.tree.selectionModel().currentChanged.connect(self._update_choose)
        self.tree.doubleClicked.connect(self._select)
        self._set_catalog(0)

    def set_source(self, source: str) -> None:
        self.sources.setCurrentIndex(_SOURCES.index(source))

    def _set_catalog(self, index: int) -> None:
        source = _SOURCES[index]
        if source not in self._models:
            model = QStandardItemModel(self)
            for rubric in _catalog()[source]:
                self._append(model.invisibleRootItem(), rubric)
            self._models[source] = model
        self._filter.setSourceModel(self._models[source])
        self._apply_filter(self.search.text())

    def _append(self, parent: QStandardItem, rubric: Rubric) -> None:
        item = QStandardItem(rubric["name"])
        item.setData(search_key(rubric["name"]), _NAME_KEY)
        parent.appendRow(item)
        for child in rubric.get("children", []):
            self._append(item, child)

    def _apply_filter(self, text: str) -> None:
        pattern = QRegularExpression.escape(search_key(text.strip()))
        self._filter.setFilterRegularExpression(pattern)
        if pattern:
            self.tree.expandAll()
        else:
            self.tree.collapseAll()
        self.empty.setVisible(self._filter.rowCount() == 0)
        self._update_choose(self.tree.currentIndex())

    def _update_choose(self, index: QModelIndex) -> None:
        self.choose.setEnabled(index.isValid() and not self._filter.hasChildren(index))

    def _accept_current(self) -> None:
        self._select(self.tree.currentIndex())

    def _select(self, index: QModelIndex) -> None:
        if index.isValid() and not self._filter.hasChildren(index):
            self.queryPicked.emit(str(index.data()))
            self.accept()
