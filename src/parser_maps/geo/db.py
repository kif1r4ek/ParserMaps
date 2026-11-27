"""Движок справочника географии (read-only для приложения)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unicodedata import normalize

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine


def search_key(value: str) -> str:
    return normalize("NFKC", value).casefold().replace("ё", "е")


def make_geo_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}", future=True)

    @event.listens_for(engine, "connect")
    def _register_search(dbapi_connection, _record):  # type: ignore[no-untyped-def]
        # Встроенный SQLite lower() меняет регистр только ASCII.
        dbapi_connection.create_function("geo_search_key", 1, search_key, deterministic=True)

    return engine


def build_search_index(db: sqlite3.Connection) -> None:
    """Индекс производного справочника. Вызывается при сборке, до открытия приложения."""
    db.create_function("geo_search_key", 1, search_key, deterministic=True)
    with db:
        db.execute("SAVEPOINT build_locality_search")
        db.execute("DROP TABLE IF EXISTS locality_search")
        db.execute(
            "CREATE TABLE locality_search ("
            "name_key TEXT COLLATE NOCASE NOT NULL, locality_id INTEGER NOT NULL, "
            "PRIMARY KEY (name_key, locality_id)) WITHOUT ROWID"
        )
        for name in ("name", "name_ascii"):
            db.execute(
                f"INSERT OR IGNORE INTO locality_search "
                f"SELECT geo_search_key({name}), id FROM locality WHERE {name} <> ''"
            )
        db.execute("RELEASE build_locality_search")
