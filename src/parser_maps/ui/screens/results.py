"""Экран «Результаты»: фильтры-чипы, виртуальная таблица, панель деталей, экспорт."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from parser_maps.export.exporter import export_csv, export_xlsx
from parser_maps.ui.filters import ResultFilter
from parser_maps.ui.job_controls import JobControls
from parser_maps.ui.organization_card import OrganizationCard
from parser_maps.ui.table_model import OrganizationsModel


class ResultsScreen(QWidget):
    rowsVisible = Signal(list)  # source_id видимых строк — для приоритета P1
    pauseRequested = Signal()
    stopRequested = Signal()

    def __init__(self, model: OrganizationsModel) -> None:
        super().__init__()
        self.model = model

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Результаты")
        title.setObjectName("H1")
        header.addWidget(title)
        header.addSpacing(16)
        # Управление идущей задачей прямо здесь: после «Запустить» приложение открывает этот экран.
        self.controls = JobControls(hide_when_idle=True)
        self.controls.pauseClicked.connect(self.pauseRequested)
        self.controls.stopClicked.connect(self.stopRequested)
        header.addWidget(self.controls, 1)
        header.addSpacing(16)
        self.count = QLabel("0")
        self.count.setObjectName("Muted")
        header.addWidget(self.count)
        root.addLayout(header)

        # фильтры
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по названию и адресу…")
        self.search.textChanged.connect(self._apply)
        filters.addWidget(self.search, 2)
        self.chip_no_site = self._chip("Без сайта")
        self.chip_phone = self._chip("С телефоном")
        self.chip_dedup = self._chip("Без дублей")
        for chip in (self.chip_no_site, self.chip_phone, self.chip_dedup):
            chip.toggled.connect(self._apply)
            filters.addWidget(chip)
        self.btn_clear_processed = QPushButton("Снять все отметки")
        self.btn_clear_processed.setToolTip(
            "Снять отметки во всех текущих результатах, включая скрытые фильтрами"
        )
        self.btn_clear_processed.clicked.connect(model.clear_processed)
        filters.addWidget(self.btn_clear_processed)
        filters.addStretch()
        self.btn_xlsx = QPushButton("Экспорт XLSX")
        self.btn_csv = QPushButton("Экспорт CSV")
        self.btn_xlsx.clicked.connect(lambda: self._export("xlsx"))
        self.btn_csv.clicked.connect(lambda: self._export("csv"))
        filters.addWidget(self.btn_xlsx)
        filters.addWidget(self.btn_csv)
        root.addLayout(filters)

        # таблица + детали
        body = QHBoxLayout()
        self.table = QTableView()
        self.table.setObjectName("ResultsTable")
        self.table.setModel(model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(False)
        widths = (140, 220, 100, 190, 220, 160, 100, 180, 160, 160, 240, 180, 180, 100, 100, 100)
        for i, width in enumerate(widths):
            self.table.setColumnWidth(i, width)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.selectionModel().selectionChanged.connect(self._on_select)
        body.addWidget(self.table, 3)

        self.detail = OrganizationCard()
        self.detail.setMaximumWidth(360)
        self.detail.setPlaceholderText("Выберите организацию")
        body.addWidget(self.detail, 1)
        root.addLayout(body)

        model.modelReset.connect(self._update_count)
        model.modelReset.connect(self.detail.clear)
        model.modelReset.connect(self._update_clear_processed)
        model.processedChanged.connect(self._update_clear_processed)
        model.processedSaveFailed.connect(self._show_processed_error)
        self._update_count()
        self._update_clear_processed()

    def _update_clear_processed(self) -> None:
        self.btn_clear_processed.setEnabled(self.model.has_processed())

    def _show_processed_error(self) -> None:
        QMessageBox.warning(self, "Отметки лидов", "Не удалось сохранить изменения в базе.")

    def _chip(self, text: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("Chip")
        b.setText(text)
        b.setCheckable(True)
        return b

    def _apply(self) -> None:
        flt = ResultFilter(
            text=self.search.text(),
            only_without_site=self.chip_no_site.isChecked(),
            only_with_phone=self.chip_phone.isChecked(),
            dedup=self.chip_dedup.isChecked(),
        )
        self.model.set_filter(flt)

    def _update_count(self) -> None:
        self.count.setText(f"{self.model.rowCount()} из {len(self.model.all_orgs())}")

    def _on_select(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        org = self.model.org_at(rows[0].row()) if rows else None
        self.detail.set_organization(org)
        if org:
            self.rowsVisible.emit([org.source_id])

    def _export(self, fmt: str) -> None:
        orgs = self.model.view_orgs()
        if not orgs:
            QMessageBox.information(self, "Экспорт", "Нет данных для экспорта")
            return
        ext = "xlsx" if fmt == "xlsx" else "csv"
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить", f"organizations.{ext}", f"*.{ext}")
        if not path:
            return
        try:
            if fmt == "xlsx":
                export_xlsx(orgs, Path(path))
            else:
                export_csv(orgs, Path(path))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(self, "Экспорт", f"Сохранено: {len(orgs)} строк\n{path}")
