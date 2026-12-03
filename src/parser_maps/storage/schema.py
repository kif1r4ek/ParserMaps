"""Схема БД (SQLAlchemy 2.0). Соответствует модели данных из docs/ARCHITECTURE.md §9.

Нормализованные поля — для фильтров и UI; raw_json_zstd — сырой ответ источника (ADR-6),
чтобы новые поля можно было извлечь без повторного парсинга.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "job"

    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(16))  # 2gis | yandex | hybrid
    query: Mapped[str] = mapped_column(String(256))
    city_path: Mapped[str] = mapped_column(String(128))
    city_name: Mapped[str | None] = mapped_column(String(128))
    enrich_policy: Mapped[str] = mapped_column(String(16), default="filtered")
    max_items: Mapped[int | None] = mapped_column(Integer)  # лимит фазы 1 (None = полная выдача)
    area_key: Mapped[str | None] = mapped_column(String(512))  # None/"" — весь пункт, иначе id районов
    area_label: Mapped[str | None] = mapped_column(String(512))  # названия выбранных районов
    status: Mapped[str] = mapped_column(String(16), default="created")  # created|running|paused|done|error
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    stats_json: Mapped[str | None] = mapped_column(Text)

    orgs: Mapped[list[OrgSource]] = relationship(back_populates="job", cascade="all, delete-orphan")


class OrgSource(Base):
    __tablename__ = "org_source"
    __table_args__ = (UniqueConstraint("source", "source_id", "job_id", name="uq_org_per_job"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(16), index=True)
    source_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(512))
    card_url: Mapped[str] = mapped_column(String(512))
    address: Mapped[str | None] = mapped_column(String(512))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    description: Mapped[str | None] = mapped_column(Text)
    rubrics_json: Mapped[str | None] = mapped_column(Text)
    phones_json: Mapped[str | None] = mapped_column(Text)
    websites_json: Mapped[str | None] = mapped_column(Text)
    emails_json: Mapped[str | None] = mapped_column(Text)
    socials_json: Mapped[str | None] = mapped_column(Text)
    hours_json: Mapped[str | None] = mapped_column(Text)
    branch_count: Mapped[int | None] = mapped_column(Integer)
    has_website: Mapped[bool] = mapped_column(default=False, index=True)
    has_phone: Mapped[bool] = mapped_column(default=False, index=True)
    enriched: Mapped[bool] = mapped_column(default=False, index=True)
    raw_json_zstd: Mapped[bytes | None] = mapped_column(LargeBinary)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    job: Mapped[Job] = relationship(back_populates="orgs")


class ProcessedLead(Base):
    """Отметка карточки, общая для её появлений в результатах разных задач."""

    __tablename__ = "processed_lead"

    source: Mapped[str] = mapped_column(String(16), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(64), primary_key=True)
