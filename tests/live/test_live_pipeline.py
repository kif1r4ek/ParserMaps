"""Живой сквозной тест стека UI→движок (сеть, 2ГИС). Запуск: pytest -m live."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from parser_maps.app.config import Settings  # noqa: E402
from parser_maps.core.job import JobSpec  # noqa: E402
from parser_maps.core.job_service import JobService  # noqa: E402
from parser_maps.core.models import EnrichPolicy, Mode  # noqa: E402
from parser_maps.ui.table_model import OrganizationsModel  # noqa: E402


@pytest.mark.live
def test_live_jobservice_streams_to_model(tmp_path) -> None:
    app = QApplication.instance() or QApplication([])
    settings = Settings(data_dir=tmp_path)
    settings.ensure_dirs()
    service = JobService(settings)
    model = OrganizationsModel()
    service.org_event.connect(lambda e: model.upsert(e.org) if e.org else None)

    loop = QEventLoop()
    service.finished.connect(lambda _job_id: loop.quit())
    service.failed.connect(lambda _msg: loop.quit())
    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(loop.quit)
    guard.start(120_000)

    spec = JobSpec(
        mode=Mode.TWOGIS,
        query="кафе",
        city_path="moscow",
        city_name="Москва",
        enrich_policy=EnrichPolicy.ALL,
        max_items=12,
    )
    service.start(spec, source_name="2gis", windows=1)
    loop.exec()

    assert model.rowCount() >= 10
    assert any(o.has_phone for o in model.all_orgs())
    _ = app
