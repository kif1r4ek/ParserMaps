"""Конфигурация и пути приложения.

Все пользовательские данные — в %LOCALAPPDATA%\\ParserMaps (NFR-04), офлайн, без телеметрии.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _data_root() -> Path:
    base = os.environ.get("PARSER_MAPS_HOME")
    if base:
        return Path(base)
    local = os.environ.get("LOCALAPPDATA")  # Windows
    if local:
        return Path(local) / "ParserMaps"
    return Path.home() / ".parser_maps"  # запасной путь (Linux/CI)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PARSER_MAPS_", extra="ignore")

    data_dir: Path = Field(default_factory=_data_root)

    # Срок жизни снимка для повторного использования (FR-07) и хранения в БД (FR-11)
    snapshot_fresh_days: int = 30
    retention_days: int = 90

    # Гибрид (ADR §10)
    hybrid_score_threshold: float = 0.80
    hybrid_max_distance_m: float = 100.0

    # Фаза 1 «быстрые 300» (ADR-9)
    first_batch_size: int = 300

    # Браузер
    headful_offscreen: bool = True  # окно за пределами экрана (ADR-11), не headless
    block_resources: bool = True  # блокировать картинки/шрифты/тайлы/аналитику

    @property
    def db_path(self) -> Path:
        return self.data_dir / "parser_maps.db"

    @property
    def geo_db_path(self) -> Path:
        return self.data_dir / "geo.sqlite"

    @property
    def rate_state_path(self) -> Path:
        return self.data_dir / "rate_state.json"

    @property
    def twogis_projects_path(self) -> Path:
        return self.data_dir / "twogis_projects.json"

    @property
    def browser_profile_dir(self) -> Path:
        return self.data_dir / "browser_profile"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.browser_profile_dir, self.logs_dir):
            p.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
