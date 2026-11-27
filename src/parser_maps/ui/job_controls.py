"""Блок управления задачей «Пауза / Стоп + прогресс + статус».

Один и тот же виджет стоит на экранах «Парсинг» и «Результаты». Сам он состояния не хранит:
главное окно владеет состоянием задачи и рассылает его всем блокам через set_state/set_status,
поэтому кнопки на разных экранах не расходятся.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QWidget

from parser_maps.ui.widgets import JobButton


class JobControls(QWidget):
    pauseClicked = Signal()
    stopClicked = Signal()

    def __init__(self, *, hide_when_idle: bool = False) -> None:
        super().__init__()
        self._hide_when_idle = hide_when_idle
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self.pause_btn = JobButton("Пауза")
        self.pause_btn.clicked.connect(self.pauseClicked)
        self.stop_btn = JobButton("Стоп")
        self.stop_btn.clicked.connect(self.stopClicked)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)  # индикатор активности (общий объём выдачи заранее неизвестен)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(120)
        self.progress.setMaximumHeight(8)
        self.status = QLabel("")
        self.status.setObjectName("Muted")

        row.addWidget(self.pause_btn)
        row.addWidget(self.stop_btn)
        row.addWidget(self.progress)
        row.addWidget(self.status, 1)
        self.set_state(running=False)

    def set_state(self, *, running: bool, paused: bool = False, stopping: bool = False) -> None:
        active = running and not stopping
        self.pause_btn.setEnabled(active)
        self.stop_btn.setEnabled(active)
        self.pause_btn.setText("Продолжить" if paused and running else "Пауза")
        self.progress.setVisible(running and not paused)
        for w in (self.pause_btn, self.stop_btn):
            w.setVisible(running or not self._hide_when_idle)

    def set_status(self, text: str) -> None:
        self.status.setText(text)
