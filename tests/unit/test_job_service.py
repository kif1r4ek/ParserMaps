"""Жизненный цикл потока движка: «Стоп» на любом этапе, сигнал завершения — после остановки потока."""

from __future__ import annotations

import asyncio
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

import parser_maps.core.job_service as js  # noqa: E402
from parser_maps.app.config import Settings  # noqa: E402
from parser_maps.core.job import JobSpec  # noqa: E402
from parser_maps.core.models import EnrichPolicy, Mode, Organization, SourceName  # noqa: E402


class _FakePool:
    """Пул без браузера: start() «долго запускает Chromium»."""

    start_delay = 0.0
    closed = 0

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def start(self) -> None:
        await asyncio.sleep(self.start_delay)

    async def close(self) -> None:
        await asyncio.sleep(0.2)  # закрытие браузера не мгновенное
        type(self).closed += 1


class _HangingSource:
    name = SourceName.TWOGIS

    async def search(self, query: str, *, city_path: str, **kwargs):
        yield Organization(source=self.name, source_id="1", name="Орг", card_url="https://2gis.ru/firm/1")
        await asyncio.sleep(3600)

    async def enrich(self, org: Organization) -> Organization:
        return org


@pytest.fixture
def app():
    # QApplication (не QCoreApplication): тот же процесс дальше создаёт виджеты в UI-тестах
    return QApplication.instance() or QApplication([])


@pytest.fixture
def service(tmp_path, monkeypatch):
    _FakePool.start_delay = 0.0
    _FakePool.closed = 0
    monkeypatch.setattr(js, "BrowserPool", _FakePool)
    monkeypatch.setattr(js, "make_source", lambda *a, **k: _HangingSource())
    return js.JobService(Settings(data_dir=tmp_path))


def _spec() -> JobSpec:
    return JobSpec(mode=Mode.TWOGIS, query="к", city_path="m", enrich_policy=EnrichPolicy.NONE)


def _wait(app, cond, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def _collect(service) -> tuple[list[int], list[str]]:
    done: list[int] = []
    failed: list[str] = []
    service.finished.connect(done.append)
    service.failed.connect(failed.append)
    return done, failed


def test_stop_during_browser_start(app, service) -> None:
    _FakePool.start_delay = 30.0  # «Стоп» нажат, пока запускается Chromium
    done, failed = _collect(service)
    service.start(_spec(), source_name="2gis")
    time.sleep(0.2)
    service.stop()
    assert _wait(app, lambda: done or failed)
    assert done == [-1] and not failed
    assert _FakePool.closed == 1  # браузер закрыт и при прерванном запуске
    assert not service.running


def test_stop_during_search_and_finish_after_thread(app, service) -> None:
    done, failed = _collect(service)
    service.start(_spec(), source_name="2gis")
    time.sleep(0.3)  # поиск «завис» на ожидании ответа
    service.stop()
    assert _wait(app, lambda: done or failed, timeout=3)
    assert len(done) == 1 and done[0] > 0 and not failed
    # «finished» приходит только после закрытия браузера — повторный старт безопасен
    assert _FakePool.closed == 1
    assert not service.running


def test_shutdown_waits_for_thread(app, service) -> None:
    service.start(_spec(), source_name="2gis")
    time.sleep(0.3)
    service.shutdown(timeout_ms=5000)
    assert _FakePool.closed == 1
    app.processEvents()
    assert not service.running
