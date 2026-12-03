"""Репозиторий: преобразование доменных моделей ↔ строки БД, сохранение сырого JSON (zstd)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from itertools import batched
from typing import Any

import zstandard as zstd
from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from parser_maps.core.events import HybridReady
from parser_maps.core.models import Contact, Organization, SourceName, WorkingHours
from parser_maps.hybrid.runner import HybridRow
from parser_maps.storage.schema import Job, OrgSource, ProcessedLead

_cctx = zstd.ZstdCompressor(level=10)
_dctx = zstd.ZstdDecompressor()


def _compress(raw: dict[str, Any] | None) -> bytes | None:
    if raw is None:
        return None
    return _cctx.compress(json.dumps(raw, ensure_ascii=False).encode("utf-8"))


def decompress(blob: bytes | None) -> dict[str, Any] | None:
    if blob is None:
        return None
    return json.loads(_dctx.decompress(blob).decode("utf-8"))


def _dump_contacts(items: list[Contact]) -> str | None:
    return json.dumps([c.model_dump() for c in items], ensure_ascii=False) if items else None


def _load_contacts(text: str | None) -> list[Contact]:
    return [Contact(**d) for d in json.loads(text)] if text else []


def org_to_row(org: Organization, job_id: int, *, raw: dict[str, Any] | None = None) -> OrgSource:
    return OrgSource(
        job_id=job_id,
        source=str(org.source),
        source_id=org.source_id,
        name=org.name,
        card_url=org.card_url,
        address=org.address,
        lat=org.lat,
        lon=org.lon,
        description=org.description,
        rubrics_json=json.dumps(org.rubrics, ensure_ascii=False) if org.rubrics else None,
        phones_json=_dump_contacts(org.phones),
        websites_json=_dump_contacts(org.websites),
        emails_json=_dump_contacts(org.emails),
        socials_json=_dump_contacts(org.socials),
        hours_json=org.working_hours.model_dump_json() if org.working_hours else None,
        branch_count=org.branch_count,
        has_website=org.has_website,
        has_phone=org.has_phone,
        enriched=org.enriched,
        raw_json_zstd=_compress(raw),
    )


def row_to_org(row: OrgSource) -> Organization:
    return Organization(
        source=SourceName(row.source),
        source_id=row.source_id,
        name=row.name,
        card_url=row.card_url,
        address=row.address,
        lat=row.lat,
        lon=row.lon,
        description=row.description,
        rubrics=json.loads(row.rubrics_json) if row.rubrics_json else [],
        phones=_load_contacts(row.phones_json),
        websites=_load_contacts(row.websites_json),
        emails=_load_contacts(row.emails_json),
        socials=_load_contacts(row.socials_json),
        working_hours=WorkingHours.model_validate_json(row.hours_json) if row.hours_json else None,
        branch_count=row.branch_count,
        enriched=row.enriched,
    )


class LeadRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def processed_keys(self) -> set[tuple[str, str]]:
        rows = self.s.execute(select(ProcessedLead.source, ProcessedLead.source_id))
        return {(source, source_id) for source, source_id in rows}

    def set_processed(self, keys: set[tuple[str, str]], checked: bool) -> None:
        if checked:
            stmt = sqlite_insert(ProcessedLead).on_conflict_do_nothing()
            self.s.execute(stmt, [{"source": source, "source_id": sid} for source, sid in keys])
        else:
            key = tuple_(ProcessedLead.source, ProcessedLead.source_id)
            for batch in batched(keys, 400):
                self.s.execute(delete(ProcessedLead).where(key.in_(batch)))



class JobRepository:
    def __init__(self, session: Session) -> None:
        self.s = session

    def create_job(
        self,
        *,
        mode: str,
        query: str,
        city_path: str,
        city_name: str | None,
        enrich_policy: str,
        max_items: int | None = None,
        area_key: str = "",
        area_label: str | None = None,
    ) -> Job:
        job = Job(
            mode=mode,
            query=query,
            city_path=city_path,
            city_name=city_name,
            enrich_policy=enrich_policy,
            max_items=max_items,
            area_key=area_key,
            area_label=area_label,
        )
        self.s.add(job)
        self.s.flush()
        return job

    def upsert_org(self, org: Organization, job_id: int, *, raw: dict[str, Any] | None = None) -> OrgSource:
        """Вставить или обновить организацию в рамках задачи (ключ source+source_id+job)."""
        existing = self.s.scalar(
            select(OrgSource).where(
                OrgSource.job_id == job_id,
                OrgSource.source == str(org.source),
                OrgSource.source_id == org.source_id,
            )
        )
        row = org_to_row(org, job_id, raw=raw)
        if existing is None:
            self.s.add(row)
            return row
        # обновляем поля (фаза 2 обогащает существующую запись)
        for attr in (
            "name", "card_url", "address", "lat", "lon", "description",
            "rubrics_json", "phones_json", "websites_json", "emails_json",
            "socials_json", "hours_json", "branch_count", "has_website",
            "has_phone", "enriched",
        ):
            setattr(existing, attr, getattr(row, attr))
        if row.raw_json_zstd is not None:
            existing.raw_json_zstd = row.raw_json_zstd
        return existing

    def orgs_for_job(self, job_id: int) -> list[OrgSource]:
        return list(self.s.scalars(select(OrgSource).where(OrgSource.job_id == job_id)))

    def save_hybrid_result(self, job: Job, result: HybridReady) -> None:
        """Снимок карточек и точные пары, полученные в этом запуске."""
        cards: dict[tuple[SourceName, str], Organization] = {}
        pairs = []
        for row in result.rows:
            for org in (row.gis, row.yandex):
                if org is not None:
                    cards[org.source, org.source_id] = org
            pairs.append({
                "name": row.name,
                "gis": row.gis.source_id if row.gis else None,
                "yandex": row.yandex.source_id if row.yandex else None,
                "score": row.score,
                "diffs": sorted(row.diffs),
            })
        self.s.add_all(org_to_row(org, job.id) for org in cards.values())
        job.stats_json = json.dumps({"row_count": len(pairs), "pairs": pairs}, ensure_ascii=False)

    def load_hybrid_result(self, job: Job) -> HybridReady:
        if not job.stats_json:
            return HybridReady()
        pairs = json.loads(job.stats_json)["pairs"]
        cards = {(row.source, row.source_id): row_to_org(row) for row in self.orgs_for_job(job.id)}
        rows = []
        for pair in pairs:
            gis = cards.get((SourceName.TWOGIS, pair["gis"]))
            yandex = cards.get((SourceName.YANDEX, pair["yandex"]))
            if gis is not None or yandex is not None:
                rows.append(HybridRow(
                    name=pair["name"],
                    in_2gis=gis is not None,
                    in_yandex=yandex is not None,
                    gis=gis,
                    yandex=yandex,
                    score=pair["score"],
                    diffs=set(pair["diffs"]),
                ))
        return HybridReady.from_rows(rows)

    def recent_job_orgs(
        self,
        *,
        mode: str,
        query: str,
        city_path: str,
        within_days: int,
        need_items: int | None = None,
        area_key: str = "",
    ) -> list[Organization] | None:
        """Организации недавней завершённой задачи (снимок) для повторного использования (FR-07).

        Снимок подходит, только если его покрытие не меньше требуемого: его max_items is None
        (полная выдача) либо (need_items задан и cached.max_items >= need_items). Иначе None.
        """
        cutoff = datetime.now() - timedelta(days=within_days)
        jobs = self.s.scalars(
            select(Job)
            .where(
                Job.mode == mode,
                Job.query == query,
                Job.city_path == city_path,
                func.coalesce(Job.area_key, "") == area_key,  # снимок по тем же районам
                Job.status == "done",
                Job.finished_at.is_not(None),
                Job.finished_at >= cutoff,
            )
            .order_by(Job.finished_at.desc())
        )
        for job in jobs:
            if job.max_items is None:
                return [row_to_org(r) for r in self.orgs_for_job(job.id)]
            if need_items is not None and job.max_items >= need_items:
                return [row_to_org(r) for r in self.orgs_for_job(job.id)]
        return None

    def purge_expired(self, retention_days: int) -> int:
        """Удалить данные старше срока хранения (FR-11): организации и сами задачи.

        Возвращает число удалённых организаций. Незавершённые задачи (running) не трогаем.
        fetched_at/created_at пишутся SQLite-шным CURRENT_TIMESTAMP (UTC), поэтому и порог — в UTC.
        """
        cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=retention_days)
        result = self.s.execute(delete(OrgSource).where(OrgSource.fetched_at < cutoff))
        orgs = int(getattr(result, "rowcount", 0) or 0)
        self.s.execute(delete(Job).where(Job.created_at < cutoff, Job.status != "running"))
        return orgs
