"""Виртуальная табличная модель результатов (NFR-03): работает на 50k+ строк."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt

from parser_maps.core.models import Organization
from parser_maps.export.columns import COLUMNS
from parser_maps.ui.filters import ResultFilter, apply_filter

_Index = QModelIndex | QPersistentModelIndex


class OrganizationsModel(QAbstractTableModel):
    """Хранит все организации, показывает отфильтрованное подмножество."""

    def __init__(self) -> None:
        super().__init__()
        self._all: list[Organization] = []
        self._by_id: dict[tuple[str, str], int] = {}  # (source, source_id) -> индекс в _all
        self._view: list[Organization] = []
        self._filter = ResultFilter()
        self._columns = COLUMNS

    # --- Qt API ---
    def rowCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._view)

    def columnCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._columns)

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role != Qt.ItemDataRole.DisplayRole:
            return None
        org = self._view[index.row()]
        return self._columns[index.column()].value(org)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self._columns[section].title
        return section + 1

    # --- данные ---
    def org_at(self, row: int) -> Organization | None:
        return self._view[row] if 0 <= row < len(self._view) else None

    def all_orgs(self) -> list[Organization]:
        return list(self._all)

    def view_orgs(self) -> list[Organization]:
        """Текущее отфильтрованное подмножество (для экспорта «что вижу»)."""
        return list(self._view)

    def set_orgs(self, orgs: list[Organization]) -> None:
        self.beginResetModel()
        self._all = list(orgs)
        self._by_id = {(str(o.source), o.source_id): i for i, o in enumerate(self._all)}
        self._reapply()
        self.endResetModel()

    def upsert(self, org: Organization) -> None:
        """Добавить или обновить одну организацию (с пересбором представления)."""
        self.upsert_many([org])

    def upsert_many(self, orgs: list[Organization]) -> None:
        """Добавить/обновить пачку организаций за один пересбор (стриминг из движка)."""
        if not orgs:
            return
        for org in orgs:
            key = (str(org.source), org.source_id)
            idx = self._by_id.get(key)
            if idx is None:
                self._all.append(org)
                self._by_id[key] = len(self._all) - 1
            else:
                self._all[idx] = org
        self.beginResetModel()
        self._reapply()
        self.endResetModel()

    def set_filter(self, flt: ResultFilter) -> None:
        self._filter = flt
        self.beginResetModel()
        self._reapply()
        self.endResetModel()

    def _reapply(self) -> None:
        self._view = apply_filter(self._all, self._filter)
