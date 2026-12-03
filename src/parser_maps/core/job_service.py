"""Мост движка (asyncio) и интерфейса (Qt): движок крутится в отдельном потоке.

UI общается с движком только через сигналы и методы этого класса (ADR-7). Пауза/стоп
передаются в asyncio-поток потокобезопасно через call_soon_threadsafe.

Жизненный цикл: JobService держит ссылку на поток до сигнала QThread.finished (поток полностью
завершился, браузер закрыт) и только тогда сообщает UI об окончании — иначе Qt уничтожил бы
работающий поток, а повторный «Запустить» наткнулся бы на ещё занятый профиль браузера.
"""

from __future__ import annotations

import asyncio
import threading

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
from parser_maps.sources.factory import make_source
from parser_maps.storage.db import Database


class _EngineThread(QThread):
    progress = Signal(object)  # Progress
    org_event = Signal(object)  # OrgFound
    hybrid_ready = Signal(object)  # HybridReady

    def __init__(self, settings: Settings, spec: JobSpec, source_name: str, windows: int) -> None:
        super().__init__()
        self._settings = settings
        self._spec = spec
        self._source_name = source_name
        self._windows = max(1, windows)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._main_task: asyncio.Task[None] | None = None
        self._ctrl: Orchestrator | HybridCoordinator | None = None
        self._lock = threading.Lock()
        self.stop_requested = False
        # Итог (читается в UI-потоке после QThread.finished)
        self.job_id: int = -1
        self.error: str | None = None

    def run(self) -> None:  # выполняется в отдельном потоке
        try:
            asyncio.run(self._main())
        except asyncio.CancelledError:
            logger.info("Задача остановлена до начала парсинга")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Движок упал: {}", exc)
            self.error = str(exc) or exc.__class__.__name__

    def _on_event(self, e: object) -> None:
        if isinstance(e, Progress):
            self.progress.emit(e)
        elif isinstance(e, HybridReady):
            self.hybrid_ready.emit(e)
        elif isinstance(e, OrgFound):
            self.org_event.emit(e)

    async def _main(self) -> None:
        with self._lock:
            if self.stop_requested:
                return
            self._loop = asyncio.get_running_loop()
            self._main_task = asyncio.current_task()
        self._settings.ensure_dirs()
        pool = BrowserPool(
            self._settings.browser_profile_dir,
            size=self._windows,
            block_resources=self._settings.block_resources,
        )
        try:
            await pool.start()
            db = Database(self._settings.db_path)
            store = RateStore(self._settings.rate_state_path)
            ctrl: Orchestrator | HybridCoordinator
            if self._spec.mode is Mode.HYBRID:
                ctrl = HybridCoordinator(self._settings, pool, db, store=store, on_event=self._on_event)
            else:
                source = make_source(self._source_name, pool, store, self._settings)
                ctrl = Orchestrator(source, db, enrich_workers=self._windows, on_event=self._on_event)
            self._ctrl = ctrl
            if self.stop_requested:  # «Стоп» пришёл, пока запускался браузер
                ctrl.stop()
            if isinstance(ctrl, Orchestrator):
                self.job_id = await ctrl.run(self._spec)
            else:
                await ctrl.run(self._spec)
                if ctrl.job_id is not None:
                    self.job_id = ctrl.job_id
        finally:
            await pool.close()

    # --- потокобезопасное управление ---
    def _call(self, fn) -> None:  # noqa: ANN001
        with self._lock:
            loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(fn)
            except RuntimeError:  # цикл уже закрыт — задача и так завершилась
                pass

    def pause(self) -> None:
        self._call(lambda: self._ctrl.pause() if self._ctrl else None)

    def resume(self) -> None:
        self._call(lambda: self._ctrl.resume() if self._ctrl else None)

    def stop(self) -> None:
        with self._lock:
            self.stop_requested = True

        def do_stop() -> None:
            if self._ctrl is not None:
                self._ctrl.stop()
            elif self._main_task is not None:
                self._main_task.cancel()  # ещё запускается браузер — прерываем запуск

        self._call(do_stop)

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
    finished = Signal(int)  # job_id (-1 для Гибрида и остановленной до старта задачи)
    failed = Signal(str)

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._settings = settings
        self._thread: _EngineThread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None

    @property
    def stop_requested(self) -> bool:
        return self._thread is not None and self._thread.stop_requested

    def start(self, spec: JobSpec, *, source_name: str, windows: int = 1) -> None:
        if self.running:
            raise RuntimeError("Задача уже выполняется")
        t = _EngineThread(self._settings, spec, source_name, windows)
        t.progress.connect(self.progress)
        t.org_event.connect(self.org_event)
        t.hybrid_ready.connect(self.hybrid_ready)
        t.finished.connect(self._on_thread_finished)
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

    def shutdown(self, timeout_ms: int = 20000) -> None:
        """Остановить задачу и дождаться потока (при закрытии приложения)."""
        t = self._thread
        if t is None:
            return
        t.stop()
        if not t.wait(timeout_ms):
            logger.warning("Поток движка не завершился за {} мс", timeout_ms)

    def _on_thread_finished(self) -> None:
        t = self._thread
        if t is None:
            return
        self._thread = None
        if t.error is not None:
            self.failed.emit(t.error)
        else:
            self.finished.emit(t.job_id)
