"""Тесты слоя хранения: round-trip модели, upsert-обогащение, очистка по сроку."""

from __future__ import annotations

from datetime import datetime, timedelta

from parser_maps.core.models import Contact, Organization, SourceName, WorkingHours
from parser_maps.storage.db import Database
from parser_maps.storage.repository import JobRepository, decompress, row_to_org


def _org(enriched: bool = False) -> Organization:
    return Organization(
        source=SourceName.TWOGIS,
        source_id="123",
        name="Кафе Тест",
        card_url="https://2gis.ru/firm/123",
        address="ул. Примерная, 1",
        lat=55.7,
        lon=37.6,
        rubrics=["Кафе"],
        phones=[Contact(kind="phone", value="+74950000001")] if enriched else [],
        websites=[Contact(kind="website", value="http://example.com")] if enriched else [],
        working_hours=WorkingHours(by_day={"Mon": [("11:00", "22:00")]}),
        enriched=enriched,
    )


def test_roundtrip(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    with db.session() as s:
        repo = JobRepository(s)
        job = repo.create_job(
            mode="2gis", query="кафе", city_path="moscow", city_name="Москва", enrich_policy="filtered"
        )
        repo.upsert_org(_org(enriched=True), job.id, raw={"id": "123", "name": "Кафе Тест"})
    with db.session() as s:
        rows = JobRepository(s).orgs_for_job(job.id)
        assert len(rows) == 1
        org = row_to_org(rows[0])
        assert org.name == "Кафе Тест"
        assert org.phones[0].value == "+74950000001"
        assert org.has_website and org.has_phone
        assert org.working_hours.by_day["Mon"] == [("11:00", "22:00")]
        assert decompress(rows[0].raw_json_zstd) == {"id": "123", "name": "Кафе Тест"}


def test_upsert_enriches_existing(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    with db.session() as s:
        repo = JobRepository(s)
        job = repo.create_job(
            mode="2gis", query="кафе", city_path="moscow", city_name=None, enrich_policy="all"
        )
        repo.upsert_org(_org(enriched=False), job.id)  # фаза 1
    with db.session() as s:
        repo = JobRepository(s)
        repo.upsert_org(_org(enriched=True), job.id)  # фаза 2 обновляет ту же запись
    with db.session() as s:
        rows = JobRepository(s).orgs_for_job(job.id)
        assert len(rows) == 1  # не дубль
        assert rows[0].enriched and rows[0].has_phone


def test_purge_expired(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    with db.session() as s:
        repo = JobRepository(s)
        job = repo.create_job(mode="2gis", query="к", city_path="m", city_name=None, enrich_policy="none")
        row = repo.upsert_org(_org(), job.id)
        s.flush()
        row.fetched_at = datetime.now() - timedelta(days=100)
    with db.session() as s:
        deleted = JobRepository(s).purge_expired(retention_days=90)
        assert deleted == 1


def test_purge_removes_old_jobs(tmp_path) -> None:
    from parser_maps.storage.schema import Job

    db = Database(tmp_path / "t.db")
    with db.session() as s:
        repo = JobRepository(s)
        old = repo.create_job(mode="2gis", query="к", city_path="m", city_name=None, enrich_policy="none")
        fresh = repo.create_job(mode="2gis", query="к", city_path="m", city_name=None, enrich_policy="none")
        s.flush()
        old.created_at = datetime.now() - timedelta(days=120)
        old.status = "done"
        old_id, fresh_id = old.id, fresh.id
    with db.session() as s:
        JobRepository(s).purge_expired(retention_days=90)
    with db.session() as s:
        assert s.get(Job, old_id) is None
        assert s.get(Job, fresh_id) is not None


def test_snapshot_isolated_by_district_and_coverage(tmp_path) -> None:
    db = Database(tmp_path / "t.db")
    with db.session() as s:
        repo = JobRepository(s)
        job = repo.create_job(
            mode="2gis", query="кафе", city_path="novosibirsk", city_name="Новосибирск",
            enrich_policy="none", max_items=20, area_key="101", area_label="Центральный район",
        )
        repo.upsert_org(_org(), job.id)
        job.status = "done"
        job.finished_at = datetime.now()
    with db.session() as s:
        repo = JobRepository(s)
        options = dict(mode="2gis", query="кафе", city_path="novosibirsk", within_days=30)
        cached = repo.recent_job_orgs(**options, area_key="101", need_items=10)
        assert cached is not None and len(cached) == 1
        assert repo.recent_job_orgs(**options, area_key="102", need_items=10) is None
        assert repo.recent_job_orgs(**options, area_key="", need_items=10) is None
        assert repo.recent_job_orgs(**options, area_key="101", need_items=30) is None
        assert repo.recent_job_orgs(**options, area_key="101", need_items=None) is None
