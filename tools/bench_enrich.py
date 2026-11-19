"""Замер скорости обогащения 2ГИС при разном числе окон (ручной инструмент, нужна сеть).

Запуск:  uv run python tools/bench_enrich.py [город] [ниша] [кол-во]
Пример:  uv run python tools/bench_enrich.py novosibirsk кафе 12
"""

from __future__ import annotations

import asyncio
import sys
import time

from parser_maps.app.config import get_settings
from parser_maps.browser.pool import BrowserPool
from parser_maps.core.ratestore import RateStore
from parser_maps.sources.twogis.source import TwoGisSource


async def _enrich_all(orgs, n_windows: int) -> float:
    s = get_settings()
    pool = BrowserPool(s.browser_profile_dir, size=n_windows, block_resources=True)
    await pool.start()
    try:
        src = TwoGisSource(pool, RateStore(s.rate_state_path).make_limiter("2gis"))
        q: asyncio.Queue = asyncio.Queue()
        for o in orgs:
            q.put_nowait(o.model_copy(update={"enriched": False}))

        async def worker() -> None:
            while True:
                try:
                    o = q.get_nowait()
                except asyncio.QueueEmpty:
                    return
                await src.enrich(o)

        t = time.monotonic()
        await asyncio.gather(*[worker() for _ in range(n_windows)])
        return time.monotonic() - t
    finally:
        await pool.close()


async def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    city = sys.argv[1] if len(sys.argv) > 1 else "novosibirsk"
    query = sys.argv[2] if len(sys.argv) > 2 else "кафе"
    count = int(sys.argv[3]) if len(sys.argv) > 3 else 12

    s = get_settings()
    s.ensure_dirs()
    pool = BrowserPool(s.browser_profile_dir, size=1, block_resources=True)
    await pool.start()
    try:
        src = TwoGisSource(pool, RateStore(s.rate_state_path).make_limiter("2gis"))
        orgs = []
        async for o in src.search(query, city_path=city, max_items=count + 3):
            orgs.append(o)
    finally:
        await pool.close()
    orgs = orgs[:count]
    print(f"Карточек для замера: {len(orgs)}")
    for n in (1, 3):
        dt = await _enrich_all(orgs, n)
        print(f"  {n} окн: {len(orgs)} за {dt:.1f}с = {len(orgs) / dt:.2f} карт/с")


if __name__ == "__main__":
    asyncio.run(main())
