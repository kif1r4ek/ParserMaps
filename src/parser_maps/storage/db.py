"""Движок БД и сессии. SQLite в режиме WAL (ADR-6)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from parser_maps.storage.schema import Base

# Сопоставление типов SQLAlchemy → SQLite для ALTER TABLE ADD COLUMN.
_SQLITE_TYPE = {"INTEGER": "INTEGER", "VARCHAR": "VARCHAR", "TEXT": "TEXT", "FLOAT": "FLOAT",
                "BOOLEAN": "BOOLEAN", "DATETIME": "DATETIME", "BLOB": "BLOB"}


def _apply_light_migrations(engine: Engine) -> None:
    """Добавить недостающие колонки (аддитивные изменения схемы) до появления Alembic.

    Покрывает только ADD COLUMN; сложные миграции появятся с Alembic на этапе сборки.
    """
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                col_type = _SQLITE_TYPE.get(col.type.__class__.__name__.upper(), "TEXT")
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}'))


def make_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}", future=True)

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_conn, _record):  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()

    return engine


class Database:
    def __init__(self, db_path: Path) -> None:
        self.engine = make_engine(db_path)
        self._Session = sessionmaker(self.engine, expire_on_commit=False)
        Base.metadata.create_all(self.engine)
        _apply_light_migrations(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self._Session()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()
