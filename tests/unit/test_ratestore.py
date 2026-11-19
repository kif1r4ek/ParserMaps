"""Тесты персистентного хранилища безопасной частоты."""

from __future__ import annotations

from parser_maps.core.ratelimit import RateLimitConfig
from parser_maps.core.ratestore import RateStore


def test_persist_and_reload(tmp_path) -> None:
    p = tmp_path / "rate_state.json"
    store = RateStore(p)
    assert store.get("2gis") is None
    store.set("2gis", 2.5)
    # новый экземпляр читает с диска
    assert RateStore(p).get("2gis") == 2.5


def test_small_change_not_written_but_cached(tmp_path) -> None:
    p = tmp_path / "rate_state.json"
    store = RateStore(p)
    store.set("yandex", 2.0)
    store.set("yandex", 2.02)  # <5% — на диск не пишем
    assert store.get("yandex") == 2.02  # но в памяти обновили
    assert RateStore(p).get("yandex") == 2.0  # на диске прежнее


def test_make_limiter_warm_start_and_autosave(tmp_path) -> None:
    p = tmp_path / "rate_state.json"
    store = RateStore(p)
    store.set("2gis", 3.0)
    lim = store.make_limiter("2gis")
    assert lim.rate == 3.0  # тёплый старт с сохранённой частоты
    # рост частоты автосохраняется (после накопления >5%)
    for _ in range(5):
        lim.on_success()
    assert RateStore(p).get("2gis") > 3.0


def test_make_limiter_cold_start_default(tmp_path) -> None:
    store = RateStore(tmp_path / "rate_state.json")
    lim = store.make_limiter("yandex")
    assert lim.rate == RateLimitConfig().start_rate  # нет записи — холодный старт


def test_failure_lowers_saved_rate(tmp_path) -> None:
    p = tmp_path / "rate_state.json"
    store = RateStore(p)
    store.set("2gis", 4.0)
    lim = store.make_limiter("2gis")
    lim.on_failure()  # капча/429 → частота падает и сохраняется сниженной
    assert RateStore(p).get("2gis") < 4.0
