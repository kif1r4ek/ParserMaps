"""Координатор Гибрида: оба источника (2ГИС ∥ Яндекс) из кэша снимков или парсингом, затем сопоставление.

FR-07: если снимок источника свежее snapshot_fresh_days — берём из БД, иначе парсим заново.
2ГИС и Яндекс — разные хосты, поэтому при парсинге идут параллельно (ADR §7).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from loguru import logger

from parser_maps.app.config import Settings
from parser_maps.browser.pool import BrowserPool
from parser_maps.core.events import HybridReady, OrgFound, Phase, Progress
from parser_maps.core.job import JobSpec
from parser_maps.core.models import Mode, Organization
from parser_maps.core.orchestrator import Orchestrator
from parser_maps.core.ratestore import RateStore
from parser_maps.hybrid.runner import build_hybrid_rows
from parser_maps.sources.factory import make_source
from parser_maps.storage.db import Database
from parser_maps.storage.repository import JobRepository, row_to_org
from parser_maps.storage.schema import Job

EventCb = Callable[[object], None]


class HybridCoordinator:
    def __init__(
        self,
        settings: Settings,
        pool: BrowserPool,
        db: Database,
        *,
        store: RateStore | None = None,
        on_event: EventCb | None = None,
    ) -> None:
        self.settings = settings
        self.pool = pool
        self.db = db
        self.store = store or RateStore(settings.rate_state_path)
        self.on_event = on_event or (lambda e: None)
        self._orchestrators: list[Orchestrator] = []
        self._stopped = False
        self.job_id: int | None = None
        # Делим окна пула между двумя источниками (минимум по одному на источник).
        self._workers_per_source = max(1, pool.size // 2)

    def pause(self) -> None:
        for o in self._orchestrators:
            o.pause()

    def resume(self) -> None:
        for o in self._orchestrators:
            o.resume()

    def stop(self) -> None:
        self._stopped = True
        for o in self._orchestrators:
            o.stop()

    async def _source_orgs(self, spec: JobSpec, source_name: str) -> list[Organization]:
        """Взять организации источника из свежего снимка или спарсить заново."""
        mode = source_name
        with self.db.session() as s:
            cached = JobRepository(s).recent_job_orgs(
                mode=mode,
                query=spec.query,
                city_path=spec.city_path,
                within_days=self.settings.snapshot_fresh_days,
                need_items=spec.max_items,
                area_key=spec.area_key,
            )
        if self._stopped:
            return []
        if cached is not None:
            logger.info("Гибрид: {} из кэша снимков ({} организаций)", source_name, len(cached))
            self.on_event(Progress(Phase.PLANNING, message=f"{source_name}: из кэша ({len(cached)})"))
            return cached

        # Окна пула делятся между источниками: Яндексу под квадраты — его половина.
        source = make_source(
            source_name, self.pool, self.store, self.settings, search_windows=self._workers_per_source
        )
        sub = replace(spec, mode=Mode(source_name))
        collected: list[Organization] = []

        def on_sub(e: object) -> None:
            if isinstance(e, OrgFound) and isinstance(e.org, Organization):
                self.on_event(e)
            elif isinstance(e, Progress) and e.phase in (Phase.SEARCH, Phase.ENRICH):
                self.on_event(e)

        orch = Orchestrator(source, self.db, enrich_workers=self._workers_per_source, on_event=on_sub)
        self._orchestrators.append(orch)
        await orch.run(sub)
        job_id = orch.job_id
        if job_id is not None:
            with self.db.session() as s:
                collected = [row_to_org(r) for r in JobRepository(s).orgs_for_job(job_id)]
        return collected

    async def run(self, spec: JobSpec) -> HybridReady:
        with self.db.session() as s:
            job = JobRepository(s).create_job(
                mode=str(Mode.HYBRID),
                query=spec.query,
                city_path=spec.city_path,
                city_name=spec.city_name,
                enrich_policy=str(spec.enrich_policy),
                max_items=spec.max_items,
                area_key=spec.area_key,
                area_label=spec.area_label,
            )
            job.status = "running"
            self.job_id = job.id

        try:
            self.on_event(Progress(Phase.PLANNING, message="Гибрид: сбор 2ГИС и Яндекс"))
            gis_orgs, yandex_orgs = await asyncio.gather(
                self._source_orgs(spec, "2gis"),
                self._source_orgs(spec, "yandex"),
            )
            self.on_event(Progress(Phase.ENRICH, message="Сопоставление карточек…"))
            rows = build_hybrid_rows(
                gis_orgs,
                yandex_orgs,
                country_code=spec.country_code,
                threshold=self.settings.hybrid_score_threshold,
                max_distance_m=self.settings.hybrid_max_distance_m,
            )
            result = HybridReady.from_rows(rows)
            self._finish_history("stopped" if self._stopped else "done", result)
        except asyncio.CancelledError:
            self._finish_history("stopped")
            raise
        except Exception:
            self._finish_history("error")
            raise

        self.on_event(result)
        self.on_event(
            Progress(
                Phase.DONE,
                message=(f"Гибрид: совпало {result.matched}, только 2ГИС {result.only_2gis}, "
                         f"только Яндекс {result.only_yandex}"),
            )
        )
        return result

    def _finish_history(self, status: str, result: HybridReady | None = None) -> None:
        with self.db.session() as s:
            job = s.get(Job, self.job_id)
            assert job is not None
            if result is not None:
                JobRepository(s).save_hybrid_result(job, result)
            job.status = status
            job.finished_at = datetime.now(UTC).replace(tzinfo=None)
