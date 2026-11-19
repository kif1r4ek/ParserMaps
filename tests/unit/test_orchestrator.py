"""Тесты оркестратора на поддельном источнике (без сети)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from parser_maps.core.events import OrgFound, Progress
from parser_maps.core.job import JobSpec
from parser_maps.core.models import Contact, EnrichPolicy, Mode, Organization, SourceName
from parser_maps.core.orchestrator import Orchestrator
from parser_maps.core.ratelimit import AdaptiveRateLimiter
from parser_maps.storage.db import Database
from parser_maps.storage.repository import JobRepository


class FakeSource:
    """Источник-заглушка: отдаёт N организаций, enrich добавляет телефон."""

    name = SourceName.TWOGIS

    def __init__(self, n: int, *, with_site: set[int] | None = None, delay: float = 0.0) -> None:
        self.n = n
        self.with_site = with_site or set()
        self.delay = delay
        self.enriched_ids: list[str] = []
        self.limiter = AdaptiveRateLimiter()

    async def search(
        self, query: str, *, city_path: str, lat=None, lon=None, max_items=None
    ) -> AsyncIterator[Organization]:
        for i in range(self.n):
            if self.delay:
                await asyncio.sleep(self.delay)
            yield Organization(
                source=self.name,
                source_id=str(i),
                name=f"Орг {i}",
                card_url=f"https://2gis.ru/firm/{i}",
                websites=[Contact(kind="website", value="http://s")] if i in self.with_site else [],
            )

    async def enrich(self, org: Organization) -> Organization:
        self.enriched_ids.append(org.source_id)
        org.phones = [Contact(kind="phone", value=f"+7495000{org.source_id:0>4}")]
        org.enriched = True
        return org


def test_full_run_enriches_all(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    src = FakeSource(5)
    orch = Orchestrator(src, db, enrich_workers=2)
    spec = JobSpec(mode=Mode.TWOGIS, query="кафе", city_path="moscow", enrich_policy=EnrichPolicy.ALL)
    job_id = asyncio.run(orch.run(spec))
    with db.session() as s:
        rows = JobRepository(s).orgs_for_job(job_id)
        assert len(rows) == 5
        assert all(r.enriched and r.has_phone for r in rows)


def test_policy_none_skips_enrich(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    src = FakeSource(4)
    orch = Orchestrator(src, db)
    spec = JobSpec(mode=Mode.TWOGIS, query="к", city_path="m", enrich_policy=EnrichPolicy.NONE)
    asyncio.run(orch.run(spec))
    assert src.enriched_ids == []


def test_filtered_yandex_skips_sites(tmp_path) -> None:
    # Для Яндекса сайт известен из списка: FILTERED обогащает только тех, у кого сайта нет.
    db = Database(tmp_path / "t.db")
    src = FakeSource(4, with_site={1, 3})
    src.name = SourceName.YANDEX
    orch = Orchestrator(src, db)
    spec = JobSpec(mode=Mode.YANDEX, query="к", city_path="moscow", enrich_policy=EnrichPolicy.FILTERED)
    asyncio.run(orch.run(spec))
    assert set(src.enriched_ids) == {"0", "2"}


def test_events_streamed(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    src = FakeSource(3)
    seen: list = []
    orch = Orchestrator(src, db, on_event=seen.append)
    spec = JobSpec(mode=Mode.TWOGIS, query="к", city_path="m", enrich_policy=EnrichPolicy.ALL)
    asyncio.run(orch.run(spec))
    org_events = [e for e in seen if isinstance(e, OrgFound)]
    progress = [e for e in seen if isinstance(e, Progress)]
    assert len(org_events) >= 3  # фаза 1 + фаза 2
    assert any(p.phase.value == "done" for p in progress)


def test_stop_halts_run(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    src = FakeSource(100, delay=0.02)
    orch = Orchestrator(src, db)
    spec = JobSpec(mode=Mode.TWOGIS, query="к", city_path="m", enrich_policy=EnrichPolicy.NONE)

    async def drive() -> int:
        task = asyncio.create_task(orch.run(spec))
        await asyncio.sleep(0.1)
        orch.stop()
        return await task

    job_id = asyncio.run(drive())
    with db.session() as s:
        rows = JobRepository(s).orgs_for_job(job_id)
        from parser_maps.storage.schema import Job

        assert s.get(Job, job_id).status == "stopped"
        assert len(rows) < 100  # остановились раньше конца
