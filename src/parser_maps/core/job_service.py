"""Мост движка (asyncio) и интерфейса (Qt): движок крутится в отдельном потоке.

UI общается с движком только через сигналы и методы этого класса (ADR-7). Пауза/стоп
передаются в asyncio-поток потокобезопасно через call_soon_threadsafe.
"""

from __future__ import annotations

import asyncio

from loguru import logger
from PySide6.QtCore import QObject, QThread, Signal

from parser_maps.app.config import Settings
from parser_maps.browser.pool import BrowserPool
from parser_maps.core.events import HybridReady, OrgFound, Progress
from parser_maps.core.hybrid_coordinator import HybridCoordinator
from parser_maps.core.job import JobSpec
from parser_maps.core.models import Mode
from parser_maps.core.orchestrator import Orchestrator
from parser_maps.core.ratestore import RateStore
from parser_maps.sources.twogis.source import TwoGisSource
from parser_maps.sources.yandex.source import YandexSource
from parser_maps.storage.db import Database


def _make_source(name: str, pool: BrowserPool, store: RateStore):  # noqa: ANN202
    if name == "2gis":
        return TwoGisSource(pool, store.make_limiter("2gis"))
    if name == "yandex":
        return YandexSource(pool, store.make_limiter("yandex"))
    raise ValueError(f"Источник пока не поддержан: {name}")


class _EngineThread(QThread):
    progress = Signal(object)  # Progress
    org_event = Signal(object)  # OrgFound
    hybrid_ready = Signal(object)  # HybridReady
    finished_job = Signal(int)  # job_id (-1 для Гибрида)
    failed = Signal(str)

    def __init__(self, settings: Settings, spec: JobSpec, source_name: str, windows: int) -> None:
        super().__init__()
        self._settings = settings
        self._spec = spec
        self._source_name = source_name
        self._windows = max(1, windows)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ctrl: Orchestrator | HybridCoordinator | None = None

    def run(self) -> None:  # выполняется в отдельном потоке
        try:
            asyncio.run(self._main())
        except Exception as exc:  # noqa: BLE001
            logger.exception("Движок упал: {}", exc)
            self.failed.emit(str(exc))

    def _on_event(self, e: object) -> None:
        if isinstance(e, Progress):
            self.progress.emit(e)
        elif isinstance(e, HybridReady):
            self.hybrid_ready.emit(e)
        elif isinstance(e, OrgFound):
            self.org_event.emit(e)

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._settings.ensure_dirs()
        pool = BrowserPool(
            self._settings.browser_profile_dir,
            size=self._windows,
            block_resources=self._settings.block_resources,
        )
        await pool.start()
        db = Database(self._settings.db_path)
        store = RateStore(self._settings.rate_state_path)
        try:
            if self._spec.mode is Mode.HYBRID:
                self._ctrl = HybridCoordinator(
                    self._settings, pool, db, store=store, on_event=self._on_event
                )
                await self._ctrl.run(self._spec)
                self.finished_job.emit(-1)
            else:
                source = _make_source(self._source_name, pool, store)
                self._ctrl = Orchestrator(source, db, enrich_workers=self._windows, on_event=self._on_event)
                job_id = await self._ctrl.run(self._spec)
                self.finished_job.emit(job_id)
        finally:
            await pool.close()

    # --- потокобезопасное управление ---
    def _call(self, fn) -> None:  # noqa: ANN001
        if self._loop and self._ctrl:
            self._loop.call_soon_threadsafe(fn)

    def pause(self) -> None:
        self._call(lambda: self._ctrl.pause() if self._ctrl else None)

    def resume(self) -> None:
        self._call(lambda: self._ctrl.resume() if self._ctrl else None)

    def stop(self) -> None:
        self._call(lambda: self._ctrl.stop() if self._ctrl else None)

    def request_priority(self, source_ids: list[str]) -> None:
        def bump() -> None:
            if isinstance(self._ctrl, Orchestrator):
                self._ctrl.request_priority(source_ids)

        self._call(bump)


class JobService(QObject):
    """Фасад для UI: запускает и контролирует одну задачу за раз."""

    progress = Signal(object)
    org_event = Signal(object)
    hybrid_ready = Signal(object)
    finished = Signal(int)
    failed = Signal(str)

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._settings = settings
        self._thread: _EngineThread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.isRunning()

    def start(self, spec: JobSpec, *, source_name: str, windows: int = 1) -> None:
        if self.running:
            raise RuntimeError("Задача уже выполняется")
        t = _EngineThread(self._settings, spec, source_name, windows)
        t.progress.connect(self.progress)
        t.org_event.connect(self.org_event)
        t.hybrid_ready.connect(self.hybrid_ready)
        t.finished_job.connect(self._on_finished)
        t.failed.connect(self._on_failed)
        self._thread = t
        t.start()

    def pause(self) -> None:
        if self._thread:
            self._thread.pause()

    def resume(self) -> None:
        if self._thread:
            self._thread.resume()

    def stop(self) -> None:
        if self._thread:
            self._thread.stop()

    def request_priority(self, source_ids: list[str]) -> None:
        if self._thread:
            self._thread.request_priority(source_ids)

    def _on_finished(self, job_id: int) -> None:
        self.finished.emit(job_id)
        self._thread = None

    def _on_failed(self, msg: str) -> None:
        self.failed.emit(msg)
        self._thread = None
