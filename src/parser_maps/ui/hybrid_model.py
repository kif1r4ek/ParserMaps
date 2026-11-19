"""Табличная модель Гибрида: одна строка = организация, поля обеих карт, подсветка расхождений."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QColor

from parser_maps.hybrid.runner import HybridRow

# Тип индекса как в супертипе QAbstractItemModel (Qt передаёт оба варианта).
_Index = QModelIndex | QPersistentModelIndex

_CHECK = "✓"
_CROSS = "—"


@dataclass(frozen=True)
class _Col:
    title: str
    value: Callable[[HybridRow], str]
    diff_key: str | None = None  # поле для подсветки расхождения


COLUMNS: list[_Col] = [
    _Col("Название", lambda r: r.name),
    _Col("2ГИС", lambda r: _CHECK if r.in_2gis else _CROSS),
    _Col("Яндекс", lambda r: _CHECK if r.in_yandex else _CROSS),
    _Col("Совпадение", lambda r: f"{r.score:.0%}" if r.score is not None else ""),
    _Col("Телефоны 2ГИС", lambda r: ", ".join(r.phones("2gis")), "phone"),
    _Col("Телефоны Яндекс", lambda r: ", ".join(r.phones("yandex")), "phone"),
    _Col("Сайт 2ГИС", lambda r: r.site("2gis"), "site_presence"),
    _Col("Сайт Яндекс", lambda r: r.site("yandex"), "site_presence"),
    _Col("Адрес 2ГИС", lambda r: r.address("2gis")),
    _Col("Адрес Яндекс", lambda r: r.address("yandex")),
]


class HybridModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self._rows: list[HybridRow] = []

    def set_rows(self, rows: list[HybridRow]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def rowCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(COLUMNS)

    def row_at(self, row: int) -> HybridRow | None:
        return self._rows[row] if 0 <= row < len(self._rows) else None

    def all_rows(self) -> list[HybridRow]:
        return list(self._rows)

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = COLUMNS[index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            return col.value(row)
        if role == Qt.ItemDataRole.BackgroundRole and col.diff_key and col.diff_key in row.diffs:
            return QColor(255, 214, 102, 70)  # мягкая подсветка расхождения
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() in (1, 2, 3):
            return int(Qt.AlignmentFlag.AlignCenter)
        return None

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section].title
        return section + 1
