"""Оркестратор задачи: фаза 1 (стрим) + фаза 2 (приоритетная очередь), пауза/стоп, запись в БД.

Приоритеты обогащения (ADR-9): P1 — строки, которые пользователь видит/выделил; P2 — остальное.
«Первые 300» фазы 1 (P0) обеспечиваются самим стримингом: организации отдаются и пишутся сразу.

Стоп — жёсткий: отменяет задачу поиска и воркеры обогащения (CancelledError прерывает любое ожидание
внутри источника — ответ карты, карточку, капчу), поэтому задача завершается за доли секунды,
а не после очередного ответа источника.
"""

from __future__ import annotations

import asyncio
import itertools
import time
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass, field

from loguru import logger

from parser_maps.core.events import OrgFound, Phase, Progress
from parser_maps.core.job import JobSpec, wants_enrich
from parser_maps.core.models import Organization, SourceName
from parser_maps.sources.base import MapSource
from parser_maps.storage.db import Database
from parser_maps.storage.repository import JobRepository

PRIO_VISIBLE = 1  # P1 — видимые/выделенные строки
PRIO_BACKGROUND = 2  # P2 — остальное

EventCb = Callable[[Progress | OrgFound], None]


@dataclass(order=True)
class _EnrichTask:
    priority: int
    seq: int
    sid: str = field(compare=False)


class Orchestrator:
    def __init__(
        self,
        source: MapSource,
        db: Database,
        *,
        enrich_workers: int = 1,
        on_event: EventCb | None = None,
    ) -> None:
        self.source = source
        self.db = db
        self.enrich_workers = max(1, enrich_workers)
        self.on_event = on_event or (lambda e: None)

        self._pause = asyncio.Event()
        self._pause.set()  # по умолчанию «не на паузе»
        self._stop = asyncio.Event()
        self._seq = itertools.count()
        self._enrich_q: asyncio.PriorityQueue[_EnrichTask] = asyncio.PriorityQueue()
        self._orgs: dict[str, Organization] = {}  # source_id -> последняя версия
        self._enriched: set[str] = set()
        self._enrich_total = 0
        self._search_task: asyncio.Task[None] | None = None
        self._workers: list[asyncio.Task[None]] = []
        self.job_id: int | None = None

    # --- управление ---
    def pause(self) -> None:
        self._pause.clear()
        self._emit(Progress(Phase.PAUSED, message="Пауза"))

    def resume(self) -> None:
        self._pause.set()

    def stop(self) -> None:
        """Остановить задачу немедленно: отменить поиск и обогащение (вызывать из цикла движка)."""
        if self._stop.is_set():
            return
        self._stop.set()
        self._pause.set()  # разблокировать ожидающих
        if self._search_task is not None:
            self._search_task.cancel()
        for w in self._workers:
            w.cancel()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def request_priority(self, source_ids: list[str]) -> None:
        """Поднять приоритет обогащения для видимых/выделенных строк (P1)."""
        for sid in source_ids:
            if sid in self._enriched or sid not in self._orgs:
                continue
            self._enrich_q.put_nowait(_EnrichTask(PRIO_VISIBLE, next(self._seq), sid))

    def _emit(self, event: Progress | OrgFound) -> None:
        try:
            self.on_event(event)
        except Exception as exc:
            logger.exception("Ошибка обработчика события: {}", exc)

    # --- запуск ---
    async def run(self, spec: JobSpec) -> int:
        """Выполнить задачу целиком. Возвращает job_id."""
        with self.db.session() as s:
            job = JobRepository(s).create_job(
                mode=str(spec.mode),
                query=spec.query,
                city_path=spec.city_path,
                city_name=spec.city_name,
                enrich_policy=str(spec.enrich_policy),
                max_items=spec.max_items,
            )
            self.job_id = job.id
        self._set_status("running")
        self._emit(
            Progress(Phase.PLANNING, message=f"Старт: {spec.query}, {spec.city_name or spec.city_path}")
        )

        if self._stop.is_set():  # стоп пришёл до старта
            return self._finish()
        self._workers = [asyncio.create_task(self._enrich_worker()) for _ in range(self.enrich_workers)]
        self._search_task = asyncio.create_task(self._run_search(spec))
        try:
            try:
                await self._search_task
            except asyncio.CancelledError:
                if not self._stop.is_set():
                    raise  # отменили саму задачу run(), а не нажали «Стоп»
            if not self._stop.is_set():
                await self._wait_enrich_or_stop()
        except Exception:
            self._set_status("error", finished=True)
            raise
        finally:
            for w in self._workers:
                w.cancel()
            await asyncio.gather(*self._workers, return_exceptions=True)
        return self._finish()

    def _finish(self) -> int:
        assert self.job_id is not None
        status = "stopped" if self._stop.is_set() else "done"
        self._set_status(status, finished=True)
        self._emit(
            Progress(
                Phase.DONE,
                found=len(self._orgs),
                enriched=len(self._enriched),
                enrich_total=self._enrich_total,
                message=status,
            )
        )
        return self.job_id

    async def _wait_enrich_or_stop(self) -> None:
        """Дождаться опустошения очереди обогащения либо «Стоп» — что раньше."""
        join = asyncio.create_task(self._enrich_q.join())
        stop = asyncio.create_task(self._stop.wait())
        try:
            await asyncio.wait({join, stop}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            join.cancel()
            stop.cancel()

    async def _run_search(self, spec: JobSpec) -> None:
        t0 = time.monotonic()
        total: int | None = None
        stream = self.source.search(
            spec.query,
            city_path=spec.city_path,
            city_name=spec.city_name,
            country_code=spec.country_code,
            lat=spec.lat,
            lon=spec.lon,
            max_items=spec.max_items,
        )
        # aclosing: при отмене генератор закрывается сразу и освобождает окно браузера
        async with aclosing(stream) as orgs:
            async for org in orgs:
                if self._stop.is_set():
                    break
                await self._pause.wait()
                self._orgs[org.source_id] = org
                self._save_org(org)
                self._emit(OrgFound(org.source_id, str(org.source), org.enriched, org))
                if not org.enriched and wants_enrich(
                    source=SourceName(org.source), has_website=org.has_website, policy=spec.enrich_policy
                ):
                    self._enrich_total += 1
                    self._enrich_q.put_nowait(_EnrichTask(PRIO_BACKGROUND, next(self._seq), org.source_id))
                found = len(self._orgs)
                dt = time.monotonic() - t0
                self._emit(
                    Progress(
                        Phase.SEARCH,
                        found=found,
                        enrich_total=self._enrich_total,
                        total=total,
                        rate=found / dt if dt else 0.0,
                    )
                )

    async def _enrich_worker(self) -> None:
        while True:
            task = await self._enrich_q.get()
            try:
                if self._stop.is_set() or task.sid in self._enriched:
                    continue
                await self._pause.wait()
                org = self._orgs.get(task.sid)
                if org is None:
                    continue
                full = await self.source.enrich(org)
                self._orgs[task.sid] = full
                self._enriched.add(task.sid)
                self._save_org(full)
                self._emit(OrgFound(task.sid, str(full.source), full.enriched, full))
                self._emit(
                    Progress(
                        Phase.ENRICH,
                        found=len(self._orgs),
                        enriched=len(self._enriched),
                        enrich_total=self._enrich_total,
                        rate=self.source.limiter.safe_rate if hasattr(self.source, "limiter") else 0.0,
                    )
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Ошибка обогащения {}: {}", task.sid, exc)
            finally:
                self._enrich_q.task_done()

    # --- БД ---
    def _save_org(self, org: Organization) -> None:
        """Записать организацию с сырым ответом (zstd) и отпустить его из памяти."""
        if self.job_id is None:
            return
        with self.db.session() as s:
            JobRepository(s).upsert_org(org, self.job_id, raw=org.raw)
        org.raw = None  # сырой JSON уже в БД; в UI и память он не нужен

    def _set_status(self, status: str, *, finished: bool = False) -> None:
        if self.job_id is None:
            return
        from datetime import datetime

        from parser_maps.storage.schema import Job

        with self.db.session() as s:
            job = s.get(Job, self.job_id)
            if job:
                job.status = status
                if finished:
                    job.finished_at = datetime.now()
