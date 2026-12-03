"""Главное окно: навигация, экраны, связка с движком и пакетный стриминг в таблицу."""

from __future__ import annotations

import json
from pathlib import Path

from loguru import logger
from PySide6.QtCore import QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from parser_maps.app.config import Settings
from parser_maps.core.events import HybridReady, OrgFound, Phase, Progress
from parser_maps.core.job import JobSpec
from parser_maps.core.job_service import JobService
from parser_maps.core.models import Mode, Organization
from parser_maps.geo.repository import GeoRepository
from parser_maps.storage.db import Database
from parser_maps.storage.repository import JobRepository, row_to_org
from parser_maps.storage.schema import Job
from parser_maps.ui.motion import install_hover_motion
from parser_maps.ui.screens.history import HistoryScreen
from parser_maps.ui.screens.hybrid import HybridScreen
from parser_maps.ui.screens.parsing import ParsingScreen
from parser_maps.ui.screens.results import ResultsScreen
from parser_maps.ui.screens.settings_screen import SettingsScreen
from parser_maps.ui.table_model import OrganizationsModel
from parser_maps.ui.theme import qss_for

_NAV = ["Парсинг", "Результаты", "Гибрид", "История", "Настройки"]


def _geo_path(settings: Settings) -> Path:
    from parser_maps.app.resources import geo_db_path

    return geo_db_path(fallback=settings.geo_db_path)


class MainWindow(QWidget):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.setObjectName("Root")
        self.setWindowTitle("ParserMaps — 2ГИС и Яндекс Карты")
        self.resize(1180, 760)
        self.settings = settings
        self._ui_state = settings.data_dir / "ui_state.json"
        self.theme = self._load_theme()

        self.geo = GeoRepository(_geo_path(settings))
        self.db = Database(settings.db_path)
        self._purge_expired()
        self.model = OrganizationsModel(self.db)
        self.job_service = JobService(settings)

        # Состояние текущей задачи — единственный источник правды для кнопок на всех экранах
        self._job_running = False
        self._job_paused = False
        self._job_stopping = False

        self._buffer: list[Organization] = []
        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(400)
        self._flush_timer.timeout.connect(self._flush_buffer)

        self.parsing = ParsingScreen(self.geo)
        self.results = ResultsScreen(self.model)
        self.hybrid = HybridScreen()
        self.history = HistoryScreen(self.db)
        self.settings_screen = SettingsScreen(settings, self.theme)

        self.stack = QStackedWidget()
        parsing_scroll = QScrollArea()
        parsing_scroll.setObjectName("PageScroll")
        parsing_scroll.setWidgetResizable(True)
        parsing_scroll.setWidget(self.parsing)
        for w in (parsing_scroll, self.results, self.hybrid, self.history, self.settings_screen):
            self.stack.addWidget(w)

        nav = self._build_nav()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(nav)
        layout.addWidget(self.stack, 1)

        self._wire()
        install_hover_motion(self)
        self.history.reload()

    # --- навигация ---
    def _build_nav(self) -> QWidget:
        nav = QWidget()
        nav.setObjectName("Nav")
        nav.setFixedWidth(200)
        box = QVBoxLayout(nav)
        box.setContentsMargins(12, 20, 12, 20)
        box.setSpacing(6)
        brand = QLabel("ParserMaps")
        brand.setObjectName("H2")
        box.addWidget(brand)
        box.addSpacing(16)
        self._nav_group = QButtonGroup(self)
        for i, name in enumerate(_NAV):
            btn = QPushButton(name)
            btn.setObjectName("NavBtn")
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.clicked.connect(lambda _=False, idx=i: self.stack.setCurrentIndex(idx))
            self._nav_group.addButton(btn)
            box.addWidget(btn)
        box.addStretch()
        return nav

    def _goto(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        self._nav_group.buttons()[idx].setChecked(True)

    # --- связи ---
    def _wire(self) -> None:
        self.parsing.startRequested.connect(self._on_start)
        for screen in (self.parsing, self.results):
            screen.pauseRequested.connect(self._on_pause)
            screen.stopRequested.connect(self._on_stop)
        self.results.rowsVisible.connect(self.job_service.request_priority)
        self.history.openJob.connect(self._open_job)
        self.settings_screen.themeChanged.connect(self._apply_theme)

        self.job_service.progress.connect(self._on_progress)
        self.job_service.org_event.connect(self._on_org)
        self.job_service.hybrid_ready.connect(self._on_hybrid)
        self.job_service.finished.connect(self._on_finished)
        self.job_service.failed.connect(self._on_failed)

    def _on_start(self, spec: JobSpec, source_name: str, windows: int) -> None:
        self.model.set_orgs([])
        self._buffer.clear()
        self._flush_timer.start()
        self._goto(1)  # Результаты — чтобы видеть стрим (там же Пауза/Стоп)
        try:
            self.job_service.start(spec, source_name=source_name, windows=windows)
        except RuntimeError as exc:
            self.parsing.set_running(False)
            self._set_status(str(exc))
            return
        self._set_job_state(running=True)
        self._set_status("Запускаю браузер…")

    # --- состояние задачи на всех экранах ---
    def _set_job_state(self, *, running: bool, paused: bool = False, stopping: bool = False) -> None:
        self._job_running, self._job_paused, self._job_stopping = running, paused, stopping
        self.parsing.set_running(running)
        for c in (self.parsing.controls, self.results.controls):
            c.set_state(running=running, paused=paused, stopping=stopping)

    def _set_status(self, text: str) -> None:
        for c in (self.parsing.controls, self.results.controls):
            c.set_status(text)

    def _on_pause(self) -> None:
        if not self._job_running or self._job_stopping:
            return
        if self._job_paused:
            self.job_service.resume()
            self._set_job_state(running=True, paused=False)
            self._set_status("Продолжаю…")
        else:
            self.job_service.pause()
            self._set_job_state(running=True, paused=True)
            self._set_status("Пауза")

    def _on_stop(self) -> None:
        if not self.job_service.running or self._job_stopping:
            return
        self._set_job_state(running=True, paused=self._job_paused, stopping=True)
        self._set_status("Останавливаю… (закрываю браузер)")
        self.job_service.stop()

    def _on_progress(self, p: Progress) -> None:
        if self._job_stopping or self._job_paused:
            return  # не перетирать «Останавливаю…»/«Пауза» прогрессом догорающих событий
        if p.phase in (Phase.SEARCH, Phase.ENRICH):
            stage = "Поиск" if p.phase is Phase.SEARCH else "Карточки"
            self._set_status(
                f"{stage}: найдено {p.found}, обогащено {p.enriched} из {p.enrich_total}, {p.rate:.1f}/с"
            )
        elif p.phase is Phase.PLANNING and p.message:
            self._set_status(p.message)

    def _on_org(self, e: OrgFound) -> None:
        if isinstance(e.org, Organization):
            self._buffer.append(e.org)

    def _on_hybrid(self, result: HybridReady) -> None:
        self.hybrid.set_result(result)
        self._goto(2)  # экран Гибрид

    def _flush_buffer(self) -> None:
        if self._buffer:
            batch, self._buffer = self._buffer, []
            self.model.upsert_many(batch)

    def _on_finished(self, job_id: int) -> None:
        self._flush_buffer()
        self._flush_timer.stop()
        verb = "Остановлено" if self._job_stopping else "Готово"
        self._set_job_state(running=False)
        self._set_status(f"{verb}. Организаций: {len(self.model.all_orgs())}")
        self.history.reload()

    def _on_failed(self, msg: str) -> None:
        self._flush_buffer()
        self._flush_timer.stop()
        self._set_job_state(running=False)
        self._set_status(f"Ошибка: {msg}")
        self.history.reload()

    def _purge_expired(self) -> None:
        """FR-11: удалить данные старше срока хранения (раз при старте приложения)."""
        try:
            with self.db.session() as s:
                n = JobRepository(s).purge_expired(self.settings.retention_days)
            if n:
                logger.info("Очистка базы: удалено {} записей старше {} дн.", n, self.settings.retention_days)
        except Exception as exc:  # noqa: BLE001 — очистка не должна мешать запуску
            logger.exception("Очистка базы не удалась: {}", exc)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 — имя метода Qt
        """При закрытии окна остановить задачу и дождаться потока движка (браузер закрывается)."""
        if self.job_service.running:
            self._set_job_state(running=True, stopping=True)
            self.job_service.shutdown()
        self._flush_timer.stop()
        super().closeEvent(event)

    def _open_job(self, job_id: int) -> None:
        with self.db.session() as s:
            job = s.get(Job, job_id)
            if job is None:
                return
            repo = JobRepository(s)
            if job.mode == Mode.HYBRID:
                hybrid = repo.load_hybrid_result(job)
            else:
                hybrid = None
                orgs = [row_to_org(r) for r in repo.orgs_for_job(job_id)]
        if hybrid is not None:
            self._on_hybrid(hybrid)
        else:
            self.model.set_orgs(orgs)
            self._goto(1)

    # --- тема ---
    def _apply_theme(self, theme: str) -> None:
        from PySide6.QtWidgets import QApplication

        self.theme = theme
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet(qss_for(theme))
        self._save_theme(theme)

    def _load_theme(self) -> str:
        try:
            return json.loads(self._ui_state.read_text()).get("theme", "light")
        except Exception:  # noqa: BLE001
            return "light"

    def _save_theme(self, theme: str) -> None:
        try:
            self.settings.ensure_dirs()
            self._ui_state.write_text(json.dumps({"theme": theme}))
        except Exception:  # noqa: BLE001, S110
            pass
