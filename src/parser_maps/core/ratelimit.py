"""Адаптивный ограничитель частоты запросов (AIMD) — по одному на источник (ADR-4).

Успех → частоту +10% (до потолка). Капча/429/подозрительно пустой ответ → частоту ×0.5 и пауза.
Достигнутая безопасная частота сохраняется между запусками (стартуем не с минимума).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class RateLimitConfig:
    min_rate: float = 0.3  # запросов/с — нижняя граница
    max_rate: float = 5.0  # потолок (поднимаем по мере уверенности)
    start_rate: float = 1.0
    increase_factor: float = 1.10  # мультипликативный рост (успех)
    decrease_factor: float = 0.5  # мультипликативное падение (неудача)
    backoff_seconds: float = 20.0  # пауза после неудачи


class AdaptiveRateLimiter:
    """Token-bucket с динамически меняющейся частотой."""

    def __init__(
        self,
        config: RateLimitConfig | None = None,
        *,
        start_rate: float | None = None,
        on_rate_change: Callable[[float], None] | None = None,
    ) -> None:
        self.cfg = config or RateLimitConfig()
        self.rate = start_rate if start_rate is not None else self.cfg.start_rate
        self.rate = max(self.cfg.min_rate, min(self.cfg.max_rate, self.rate))
        self._on_rate_change = on_rate_change
        self._lock = asyncio.Lock()
        self._next_at = 0.0
        self._paused_until = 0.0

    async def acquire(self) -> None:
        """Ждать до разрешённого момента следующего запроса."""
        async with self._lock:
            now = time.monotonic()
            start = max(now, self._next_at, self._paused_until)
            wait = start - now
            self._next_at = start + 1.0 / self.rate
        if wait > 0:
            await asyncio.sleep(wait)

    def on_success(self) -> None:
        self.rate = min(self.cfg.max_rate, self.rate * self.cfg.increase_factor)
        self._notify()

    def on_failure(self) -> None:
        """Капча / 429 / подозрительный ответ: тормозим и делаем паузу."""
        self.rate = max(self.cfg.min_rate, self.rate * self.cfg.decrease_factor)
        self._paused_until = time.monotonic() + self.cfg.backoff_seconds
        self._notify()

    def _notify(self) -> None:
        if self._on_rate_change is not None:
            try:
                self._on_rate_change(self.safe_rate)
            except Exception:  # noqa: BLE001
                pass

    @property
    def safe_rate(self) -> float:
        """Текущая безопасная частота — её сохраняем для следующего запуска."""
        return round(self.rate, 3)
