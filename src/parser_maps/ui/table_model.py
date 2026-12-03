"""Виртуальная табличная модель результатов (NFR-03): работает на 50k+ строк."""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt, Signal
from sqlalchemy.exc import SQLAlchemyError

from parser_maps.core.models import Organization
from parser_maps.export.columns import COLUMNS
from parser_maps.storage.db import Database
from parser_maps.storage.repository import LeadRepository
from parser_maps.ui.filters import ResultFilter, apply_filter

_Index = QModelIndex | QPersistentModelIndex
_PROCESSED_COLUMN = 0


class OrganizationsModel(QAbstractTableModel):
    """Хранит все организации, показывает отфильтрованное подмножество."""

    processedChanged = Signal()
    processedSaveFailed = Signal()

    def __init__(self, db: Database | None = None) -> None:
        super().__init__()
        self._all: list[Organization] = []
        self._by_id: dict[tuple[str, str], int] = {}  # (source, source_id) -> индекс в _all
        self._view: list[Organization] = []
        self._filter = ResultFilter()
        self._db = db
        self._processed: set[tuple[str, str]] = set()
        if db is not None:
            with db.session() as session:
                self._processed = LeadRepository(session).processed_keys()

    # --- Qt API ---
    def rowCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._view)

    def columnCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else 1 + len(COLUMNS)

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        org = self._view[index.row()]
        if index.column() == _PROCESSED_COLUMN:
            if role == Qt.ItemDataRole.CheckStateRole:
                checked = (str(org.source), org.source_id) in self._processed
                return Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[index.column() - 1].value(org)
        return None

    def flags(self, index: _Index) -> Qt.ItemFlag:
        flags = super().flags(index)
        if index.isValid() and index.column() == _PROCESSED_COLUMN:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index: _Index, value: object, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if (
            role != Qt.ItemDataRole.CheckStateRole
            or not index.isValid()
            or index.column() != _PROCESSED_COLUMN
        ):
            return False
        org = self._view[index.row()]
        key = (str(org.source), org.source_id)
        if value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value):
            checked = True
        elif value in (Qt.CheckState.Unchecked, Qt.CheckState.Unchecked.value):
            checked = False
        else:
            return False
        if not self._set_processed({key}, checked):
            return False
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        return True

    def has_processed(self) -> bool:
        return not self._processed.isdisjoint(self._by_id)

    def clear_processed(self) -> None:
        keys = self._processed.intersection(self._by_id)
        if keys and self._set_processed(keys, False) and self._view:
            self.dataChanged.emit(
                self.index(0, _PROCESSED_COLUMN),
                self.index(len(self._view) - 1, _PROCESSED_COLUMN),
                [Qt.ItemDataRole.CheckStateRole],
            )

    def _set_processed(self, keys: set[tuple[str, str]], checked: bool) -> bool:
        if self._db is not None:
            try:
                with self._db.session() as session:
                    LeadRepository(session).set_processed(keys, checked)
            except SQLAlchemyError:
                logger.exception("Не удалось сохранить отметки обработанных лидов")
                self.processedSaveFailed.emit()
                return False
        if checked:
            self._processed.update(keys)
        else:
            self._processed.difference_update(keys)
        self.processedChanged.emit()
        return True

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return "Обработан Лид" if section == _PROCESSED_COLUMN else COLUMNS[section - 1].title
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
