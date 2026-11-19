"""Персистентное хранилище достигнутой безопасной частоты по источнику (ADR-4).

Первый запуск разгоняется с холодного старта; последующие стартуют с ранее доказанной
безопасной частоты — парсинг быстрее с первых секунд. При капче/429 AIMD снижает частоту,
и сюда сохраняется уже сниженное значение, поэтому надёжность не страдает.
"""

from __future__ import annotations

import json
from pathlib import Path

from loguru import logger

from parser_maps.core.ratelimit import AdaptiveRateLimiter


class RateStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._cache: dict[str, float] = {}
        self._load()

    def _load(self) -> None:
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._cache = {str(k): float(v) for k, v in data.items()}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось прочитать rate_state.json: {}", exc)
            self._cache = {}

    def get(self, source: str) -> float | None:
        return self._cache.get(source)

    def set(self, source: str, rate: float) -> None:
        prev = self._cache.get(source)
        # Пишем на диск только при заметном изменении (снижаем частоту записи).
        if prev is not None and abs(prev - rate) / max(prev, 1e-6) < 0.05:
            self._cache[source] = rate
            return
        self._cache[source] = rate
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._cache, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить rate_state.json: {}", exc)

    def make_limiter(self, source: str) -> AdaptiveRateLimiter:
        """Лимитер со стартовой частотой из хранилища, автосохраняющий достигнутую частоту."""
        return AdaptiveRateLimiter(
            start_rate=self.get(source),
            on_rate_change=lambda r: self.set(source, r),
        )
