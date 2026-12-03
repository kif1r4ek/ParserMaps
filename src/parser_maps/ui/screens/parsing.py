"""Экран «Парсинг»: режим, география, ниша, политика обогащения, запуск."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from parser_maps.core.job import JobSpec
from parser_maps.core.models import EnrichPolicy, Mode
from parser_maps.geo.city_resolver import resolve_2gis
from parser_maps.geo.repository import CountryHit, GeoRepository, LocalityHit
from parser_maps.ui.geo_picker import GeoPicker
from parser_maps.ui.job_controls import JobControls
from parser_maps.ui.niche_picker import NichePicker
from parser_maps.ui.widgets import Card, JobButton, StepSpinBox

_MODES = [("2ГИС", Mode.TWOGIS, True), ("Яндекс Карты", Mode.YANDEX, True), ("Гибрид", Mode.HYBRID, True)]
_SOURCE_NAME = {Mode.TWOGIS: "2gis", Mode.YANDEX: "yandex", Mode.HYBRID: "hybrid"}
_POLICIES = [
    (
        "Без сайта (рекомендуется)",
        EnrichPolicy.FILTERED,
        "В 2ГИС проверяет сайт и контакты в каждой карточке.\n"
        "В Яндексе ищет описание только у организаций, чей сайт не указан в списке.",
    ),
    (
        "Все карточки",
        EnrichPolicy.ALL,
        "Открывает все карточки. В 2ГИС догружает контакты и сайты,\n"
        "в Яндексе — описание организации, если оно доступно.",
    ),
    (
        "Быстрый сбор",
        EnrichPolicy.NONE,
        "Берёт данные из списка: название, адрес и ссылку на карточку.\n"
        "В Яндексе — также телефоны и сайты, если они указаны. Карточки не открывает.",
    ),
]


class ParsingScreen(QWidget):
    startRequested = Signal(object, str, int)  # JobSpec, source_name, windows
    pauseRequested = Signal()
    stopRequested = Signal()

    def __init__(self, geo: GeoRepository) -> None:
        super().__init__()
        self.geo = geo
        self.mode = Mode.TWOGIS
        self.place: LocalityHit | CountryHit | None = None
        self._niche_picker: NichePicker | None = None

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
            btn.setObjectName("SourceMode")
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
        self.geo_picker.placeSelected.connect(self._on_place)
        geo_card.add(self.geo_picker)
        root.addWidget(geo_card)

        # ниша + параметры
        niche_card = Card("Ниша и параметры")
        niche_actions = QHBoxLayout()
        browse_niches = QPushButton("Выбрать нишу из списка")
        browse_niches.clicked.connect(self._open_niche_picker)
        niche_actions.addWidget(browse_niches)
        niche_actions.addStretch()
        niche_card.layout_box().addLayout(niche_actions)
        self.niche = QLineEdit()
        self.niche.setPlaceholderText("Например: кафе, шиномонтаж, стоматология…")
        niche_card.add(self.niche)

        self._policy_group = QButtonGroup(self)
        pol_row = QHBoxLayout()
        pol_row.addWidget(QLabel("Карточки:"))
        for i, (label, _policy, hint) in enumerate(_POLICIES):
            rb = QRadioButton(label)
            rb.setToolTip(hint)
            rb.setAccessibleDescription(hint)
            rb.setChecked(i == 0)
            self._policy_group.addButton(rb, i)
            pol_row.addWidget(rb)
        pol_row.addStretch()
        niche_card.layout_box().addLayout(pol_row)

        params_row = QHBoxLayout()
        params_row.addWidget(QLabel("Окон браузера:"))
        self.windows = StepSpinBox()
        self.windows.setRange(1, 6)
        self.windows.setValue(3)  # 3 окна ≈ 1.8× к обогащению против 1 (замер tools/bench_enrich.py)
        params_row.addWidget(self.windows)
        params_row.addSpacing(20)
        params_row.addWidget(QLabel("Лимит (0 — без лимита):"))
        self.limit = StepSpinBox()
        self.limit.setRange(0, 100000)
        self.limit.setValue(0)
        self.limit.setSingleStep(50)
        params_row.addWidget(self.limit)
        params_row.addStretch()
        niche_card.layout_box().addLayout(params_row)
        root.addWidget(niche_card)

        # управление: «Запустить» + общий блок «Пауза / Стоп / статус» (состояние задаёт главное окно)
        ctrl = QHBoxLayout()
        self.start_btn = JobButton("Запустить")
        self.start_btn.setObjectName("Primary")
        self.start_btn.clicked.connect(self._on_start)
        self.controls = JobControls()
        self.controls.pauseClicked.connect(self.pauseRequested)
        self.controls.stopClicked.connect(self.stopRequested)
        ctrl.addWidget(self.start_btn)
        ctrl.addWidget(self.controls, 1)
        root.addLayout(ctrl)
        root.addStretch()

    def _set_mode(self, mode: Mode) -> None:
        self.mode = mode
        if self._niche_picker and mode is not Mode.HYBRID:
            self._niche_picker.set_source(_SOURCE_NAME[mode])

    def _open_niche_picker(self) -> None:
        if self._niche_picker is None:
            self._niche_picker = NichePicker(self.window())
            if self.mode is not Mode.HYBRID:
                self._niche_picker.set_source(_SOURCE_NAME[self.mode])
            self._niche_picker.queryPicked.connect(self.niche.setText)
        self._niche_picker.open()
        self._niche_picker.search.setFocus()

    def _on_place(self, hit: LocalityHit | CountryHit | None) -> None:
        self.place = hit

    def _on_start(self) -> None:
        place = self.place
        if place is None:
            self.update_progress("Выберите страну или населённый пункт")
            return
        query = self.niche.text().strip()
        if not query:
            self.update_progress("Введите нишу (поисковый запрос)")
            return
        spec = JobSpec(
            mode=self.mode,
            query=query,
            city_path="",
            city_name=place.name,
            enrich_policy=_POLICIES[self._policy_group.checkedId()][1],
            max_items=self.limit.value() or None,
        )
        if isinstance(place, CountryHit):
            spec.city_path = f"country:{place.code}"
            spec.country_code = place.code
            spec.whole_country = True
        else:
            districts = self.geo_picker.selected_districts()
            if districts == []:
                self.update_progress("Выберите хотя бы один район")
                return
            ids = sorted(d.id for d in districts) if districts else None
            spec.city_path = resolve_2gis(place).city_path
            spec.country_code = place.country_code
            spec.lat, spec.lon = place.lat, place.lon
            spec.population = place.population
            spec.area_wkb = self.geo.area_wkb(place.id, ids)
            spec.area_key = ",".join(map(str, ids)) if ids else ""
            spec.area_label = ", ".join(d.name for d in districts) if districts else None
        self.set_running(True)
        self.startRequested.emit(spec, _SOURCE_NAME[self.mode], self.windows.value())

    def set_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)

    def update_progress(self, text: str) -> None:
        self.controls.set_status(text)
