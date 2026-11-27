"""Экран «Гибрид»: сопоставленная таблица 2ГИС ↔ Яндекс, фильтры, экспорт."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from parser_maps.export.hybrid_export import export_hybrid_csv, export_hybrid_xlsx
from parser_maps.hybrid.runner import HybridRow
from parser_maps.ui.hybrid_model import HybridModel


class HybridScreen(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.model = HybridModel()
        self._all_rows: list[HybridRow] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Гибрид")
        title.setObjectName("H1")
        header.addWidget(title)
        header.addStretch()
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        header.addWidget(self.summary)
        root.addLayout(header)

        bar = QHBoxLayout()
        self.chip_both = self._chip("В обеих")
        self.chip_only2gis = self._chip("Только 2ГИС")
        self.chip_onlyya = self._chip("Только Яндекс")
        self.chip_diff = self._chip("С расхождениями")
        for c in (self.chip_both, self.chip_only2gis, self.chip_onlyya, self.chip_diff):
            c.toggled.connect(self._apply)
            bar.addWidget(c)
        bar.addStretch()
        self.btn_xlsx = QPushButton("Экспорт XLSX")
        self.btn_csv = QPushButton("Экспорт CSV")
        self.btn_xlsx.clicked.connect(lambda: self._export("xlsx"))
        self.btn_csv.clicked.connect(lambda: self._export("csv"))
        bar.addWidget(self.btn_xlsx)
        bar.addWidget(self.btn_csv)
        root.addLayout(bar)

        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(False)
        for i, width in enumerate((220, 80, 90, 120, 175, 185, 170, 180, 220, 220)):
            self.table.setColumnWidth(i, width)
        root.addWidget(self.table)

        hint = QLabel("Жёлтым подсвечены поля, где 2ГИС и Яндекс расходятся.")
        hint.setObjectName("Muted")
        root.addWidget(hint)

    def _chip(self, text: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("Chip")
        b.setText(text)
        b.setCheckable(True)
        return b

    def set_result(self, result) -> None:  # HybridReady
        self._all_rows = result.rows
        self.summary.setText(
            f"совпало {result.matched} · только 2ГИС {result.only_2gis} · только Яндекс {result.only_yandex}"
        )
        self._apply()

    def _apply(self) -> None:
        rows = self._all_rows
        statuses = set()
        if self.chip_both.isChecked():
            statuses.add("both")
        if self.chip_only2gis.isChecked():
            statuses.add("2gis")
        if self.chip_onlyya.isChecked():
            statuses.add("yandex")
        if statuses:
            rows = [r for r in rows if r.status in statuses]
        if self.chip_diff.isChecked():
            rows = [r for r in rows if r.diffs]
        self.model.set_rows(rows)

    def _export(self, fmt: str) -> None:
        rows = self.model.all_rows()
        if not rows:
            QMessageBox.information(self, "Экспорт", "Нет данных для экспорта")
            return
        ext = "xlsx" if fmt == "xlsx" else "csv"
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить", f"hybrid.{ext}", f"*.{ext}")
        if not path:
            return
        try:
            if fmt == "xlsx":
                export_hybrid_xlsx(rows, Path(path))
            else:
                export_hybrid_csv(rows, Path(path))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Ошибка экспорта", str(exc))
            return
        QMessageBox.information(self, "Экспорт", f"Сохранено: {len(rows)} строк\n{path}")
