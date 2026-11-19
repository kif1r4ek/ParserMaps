"""Экран «Парсинг»: режим, география, ниша, политика обогащения, запуск."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from parser_maps.core.job import JobSpec
from parser_maps.core.models import EnrichPolicy, Mode
from parser_maps.geo.city_resolver import resolve_2gis
from parser_maps.geo.repository import GeoRepository, LocalityHit
from parser_maps.ui.geo_picker import GeoPicker
from parser_maps.ui.widgets import Card

_MODES = [("2ГИС", Mode.TWOGIS, True), ("Яндекс Карты", Mode.YANDEX, True), ("Гибрид", Mode.HYBRID, True)]
_SOURCE_NAME = {Mode.TWOGIS: "2gis", Mode.YANDEX: "yandex", Mode.HYBRID: "hybrid"}
_POLICIES = [
    ("Без сайта (рекомендуется)", EnrichPolicy.FILTERED),
    ("Все карточки", EnrichPolicy.ALL),
    ("Не открывать карточки", EnrichPolicy.NONE),
]


class ParsingScreen(QWidget):
    startRequested = Signal(object, str, int)  # JobSpec, source_name, windows
    pauseRequested = Signal()
    stopRequested = Signal()

    def __init__(self, geo: GeoRepository) -> None:
        super().__init__()
        self.geo = geo
        self.mode = Mode.TWOGIS
        self.locality: LocalityHit | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(16)
        title = QLabel("Парсинг")
        title.setObjectName("H1")
        root.addWidget(title)

        # режим
        mode_card = Card("Источник")
        mode_row = QHBoxLayout()
        self._mode_group = QButtonGroup(self)
        for label, mode, enabled in _MODES:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setEnabled(enabled)
            btn.setChecked(mode is Mode.TWOGIS)
            if not enabled:
                btn.setText(f"{label} · скоро")
            btn.clicked.connect(lambda _=False, m=mode: self._set_mode(m))
            self._mode_group.addButton(btn)
            mode_row.addWidget(btn)
        mode_row.addStretch()
        mode_card.layout_box().addLayout(mode_row)
        root.addWidget(mode_card)

        # география
        geo_card = Card("География")
        self.geo_picker = GeoPicker(geo)
        self.geo_picker.localitySelected.connect(self._on_locality)
        geo_card.add(self.geo_picker)
        root.addWidget(geo_card)

        # ниша + параметры
        niche_card = Card("Ниша и параметры")
        self.niche = QLineEdit()
        self.niche.setPlaceholderText("Например: кафе, шиномонтаж, стоматология…")
        niche_card.add(self.niche)

        self._policy_group = QButtonGroup(self)
        pol_row = QHBoxLayout()
        pol_row.addWidget(QLabel("Карточки:"))
        for i, (label, _policy) in enumerate(_POLICIES):
            rb = QRadioButton(label)
            rb.setChecked(i == 0)
            self._policy_group.addButton(rb, i)
            pol_row.addWidget(rb)
        pol_row.addStretch()
        niche_card.layout_box().addLayout(pol_row)

        params_row = QHBoxLayout()
        params_row.addWidget(QLabel("Окон браузера:"))
        self.windows = QSpinBox()
        self.windows.setRange(1, 6)
        self.windows.setValue(3)  # 3 окна ≈ 1.8× к обогащению против 1 (замер tools/bench_enrich.py)
        params_row.addWidget(self.windows)
        params_row.addSpacing(20)
        params_row.addWidget(QLabel("Лимит (0 — без лимита):"))
        self.limit = QSpinBox()
        self.limit.setRange(0, 100000)
        self.limit.setValue(0)
        self.limit.setSingleStep(50)
        params_row.addWidget(self.limit)
        params_row.addStretch()
        niche_card.layout_box().addLayout(params_row)
        root.addWidget(niche_card)

        # управление
        ctrl = QHBoxLayout()
        self.start_btn = QPushButton("Запустить")
        self.start_btn.setObjectName("Primary")
        self.start_btn.clicked.connect(self._on_start)
        self.pause_btn = QPushButton("Пауза")
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self._on_pause)
        self.stop_btn = QPushButton("Стоп")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        ctrl.addWidget(self.start_btn)
        ctrl.addWidget(self.pause_btn)
        ctrl.addWidget(self.stop_btn)
        ctrl.addStretch()
        root.addLayout(ctrl)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        self.status = QLabel("")
        self.status.setObjectName("Muted")
        root.addWidget(self.progress)
        root.addWidget(self.status)
        root.addStretch()

        self._paused = False
        self.stopping = False

    def _set_mode(self, mode: Mode) -> None:
        self.mode = mode

    def _on_locality(self, hit: LocalityHit) -> None:
        self.locality = hit

    def _on_start(self) -> None:
        if self.locality is None:
            self.status.setText("Выберите населённый пункт")
            return
        query = self.niche.text().strip()
        if not query:
            self.status.setText("Введите нишу (поисковый запрос)")
            return
        city = resolve_2gis(self.locality)
        policy = _POLICIES[self._policy_group.checkedId()][1]
        limit = self.limit.value() or None
        spec = JobSpec(
            mode=self.mode,
            query=query,
            city_path=city.city_path,
            city_name=self.locality.name,
            country_code=self.locality.country_code,
            lat=self.locality.lat,
            lon=self.locality.lon,
            enrich_policy=policy,
            max_items=limit,
        )
        self.set_running(True)
        self.startRequested.emit(spec, _SOURCE_NAME[self.mode], self.windows.value())

    def _on_pause(self) -> None:
        self._paused = not self._paused
        self.pause_btn.setText("Продолжить" if self._paused else "Пауза")
        self.pauseRequested.emit()

    def _on_stop(self) -> None:
        self.stopRequested.emit()

    def set_stopping(self) -> None:
        """«Стоп» нажат: сразу показать реакцию, не дожидаясь закрытия браузера."""
        self.stopping = True
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.status.setText("Останавливаю… (закрываю браузер)")

    def set_running(self, running: bool) -> None:
        self.stopping = False
        self.start_btn.setEnabled(not running)
        self.pause_btn.setEnabled(running)
        self.stop_btn.setEnabled(running)
        self.progress.setVisible(running)
        if not running:
            self.pause_btn.setText("Пауза")
            self._paused = False

    def update_progress(self, text: str) -> None:
        self.status.setText(text)
