"""Экран «История»: прошлые задачи из БД, открытие результатов задачи."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy import case, func, select
from sqlalchemy.orm import defer

from parser_maps.storage.db import Database
from parser_maps.storage.schema import Job, OrgSource

_HEADERS = ["Дата", "Режим", "Ниша", "Город", "Статус", "Организаций"]


class HistoryScreen(QWidget):
    openJob = Signal(int)  # job_id

    def __init__(self, db: Database) -> None:
        super().__init__()
        self.db = db
        self._job_ids: list[int] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(12)
        header = QHBoxLayout()
        title = QLabel("История")
        title.setObjectName("H1")
        header.addWidget(title)
        header.addStretch()
        self.refresh_btn = QPushButton("Обновить")
        self.refresh_btn.clicked.connect(self.reload)
        self.open_btn = QPushButton("Открыть результаты")
        self.open_btn.setObjectName("Primary")
        self.open_btn.clicked.connect(self._open_selected)
        header.addWidget(self.refresh_btn)
        header.addWidget(self.open_btn)
        root.addLayout(header)

        self.table = QTableWidget(0, len(_HEADERS))
        self.table.setHorizontalHeaderLabels(_HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(False)
        for i, width in enumerate((150, 100, 180, 250, 110, 130)):
            self.table.setColumnWidth(i, width)
        self.table.doubleClicked.connect(self._open_selected)
        root.addWidget(self.table)

    def reload(self) -> None:
        with self.db.session() as s:
            counts = dict(
                s.execute(select(OrgSource.job_id, func.count(OrgSource.id)).group_by(OrgSource.job_id)).all()
            )
            hybrid_count = case(
                (Job.mode == "hybrid", func.json_extract(Job.stats_json, "$.row_count")),
            )
            jobs = s.execute(
                select(Job, hybrid_count).options(defer(Job.stats_json))
                .order_by(Job.created_at.desc(), Job.id.desc()).limit(200)
            )
            rows = [
                (
                    j.id,
                    j.created_at.strftime("%Y-%m-%d %H:%M") if j.created_at else "",
                    "Гибрид" if j.mode == "hybrid" else str(j.mode),
                    j.query,
                    _place_label(j),
                    j.status,
                    str(count if count is not None else counts.get(j.id, 0)),
                )
                for j, count in jobs
            ]
        self.table.setRowCount(len(rows))
        self._job_ids = []
        for r, (job_id, *cols) in enumerate(rows):
            self._job_ids.append(job_id)
            for c, val in enumerate(cols):
                self.table.setItem(r, c, QTableWidgetItem(val))

    def _open_selected(self) -> None:
        rows = {i.row() for i in self.table.selectionModel().selectedRows()}
        if not rows:
            return
        idx = next(iter(rows))
        if 0 <= idx < len(self._job_ids):
            self.openJob.emit(self._job_ids[idx])


def _place_label(job: Job) -> str:
    """«Новосибирск» или «Новосибирск: Центральный район, …» для задачи по районам."""
    city = job.city_name or job.city_path
    if not job.area_label:
        return city
    label = job.area_label if len(job.area_label) <= 60 else job.area_label[:57] + "…"
    return f"{city}: {label}"
