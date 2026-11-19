"""Консольная проверка движка до появления интерфейса.

    uv run python -m parser_maps.cli search 2gis moscow "кафе" --limit 30 --enrich 5
"""

from __future__ import annotations

import argparse
import asyncio
import time

from loguru import logger

from parser_maps.app.config import get_settings
from parser_maps.browser.pool import BrowserPool
from parser_maps.core.ratelimit import AdaptiveRateLimiter
from parser_maps.sources.twogis.source import TwoGisSource


async def run_search(city: str, query: str, limit: int, enrich_n: int, windows: int) -> None:
    settings = get_settings()
    settings.ensure_dirs()
    pool = BrowserPool(settings.browser_profile_dir, size=windows, block_resources=settings.block_resources)
    await pool.start()
    try:
        source = TwoGisSource(pool, AdaptiveRateLimiter())
        collected = []
        t0 = time.monotonic()
        async for org in source.search(query, city_path=city, max_items=limit):
            collected.append(org)
            print(f"  [{len(collected):3d}] {org.name[:50]:50s} {org.address or ''}")
        dt = time.monotonic() - t0
        print(f"\nФаза 1: {len(collected)} организаций за {dt:.1f} с ({len(collected) / dt:.1f} орг/с)")
        print(f"Безопасная частота: {source.limiter.safe_rate} зап/с\n")

        for org in collected[:enrich_n]:
            t1 = time.monotonic()
            full = await source.enrich(org)
            phones = ", ".join(p.value for p in full.phones) or "—"
            site = full.websites[0].value if full.websites else "нет сайта"
            print(f"  {full.name[:40]:40s} тел: {phones:30s} {site}  ({time.monotonic() - t1:.1f}с)")
    finally:
        await pool.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("source", choices=["2gis"])
    s.add_argument("city")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=30)
    s.add_argument("--enrich", type=int, default=5)
    s.add_argument("--windows", type=int, default=1)
    args = ap.parse_args()
    if args.cmd == "search":
        logger.remove()
        logger.add(lambda m: print(m, end=""), level="INFO")
        asyncio.run(run_search(args.city, args.query, args.limit, args.enrich, args.windows))


if __name__ == "__main__":
    main()
