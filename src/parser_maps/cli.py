"""Консольная проверка движка до появления интерфейса.

    uv run python -m parser_maps.cli geo "Москва"
    uv run python -m parser_maps.cli run yandex "Новосибирск" "кафе" --district "Центральный район"
    uv run python -m parser_maps.cli run 2gis "Москва" "кафе" --limit 40 --policy all --windows 2
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from loguru import logger

from parser_maps.app.config import get_settings
from parser_maps.app.logging_setup import setup_logging
from parser_maps.browser.pool import BrowserPool
from parser_maps.core.events import OrgFound, Phase, Progress
from parser_maps.core.job import JobSpec
from parser_maps.core.models import EnrichPolicy, Mode
from parser_maps.core.orchestrator import Orchestrator
from parser_maps.core.ratestore import RateStore
from parser_maps.geo.city_resolver import resolve_2gis
from parser_maps.geo.repository import GeoRepository
from parser_maps.sources.factory import make_source
from parser_maps.storage.db import Database

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")


def _geo_repo() -> GeoRepository:
    path = Path("data/geo.sqlite")
    if not path.exists():
        path = get_settings().geo_db_path
    return GeoRepository(path)


def cmd_geo(query: str) -> None:
    geo = _geo_repo()
    for h in geo.search_localities(query, limit=10):
        city = resolve_2gis(h)
        reg = h.region_name or ""
        print(f"  {h.name:24s} {h.type:8s} нас.{h.population:>9d}  {reg:24s} 2gis:{city.city_path}")
        districts = geo.districts(h.id)
        if districts:
            print(f"      районы: {', '.join(d.name for d in districts)}")


async def cmd_run(
    source_name: str,
    city_q: str,
    query: str,
    limit: int,
    policy: str,
    windows: int,
    district_names: list[str] | None = None,
) -> None:
    settings = get_settings()
    settings.ensure_dirs()
    geo = _geo_repo()
    hits = geo.search_localities(city_q, limit=1)
    if not hits:
        print(f"Город не найден: {city_q}")
        return
    loc = hits[0]
    city = resolve_2gis(loc)
    districts = []
    if district_names:
        wanted = {n.lower() for n in district_names}
        districts = [d for d in geo.districts(loc.id) if d.name.lower() in wanted]
        if len(districts) != len(wanted):
            known = ", ".join(d.name for d in geo.districts(loc.id)) or "нет"
            print(f"Район не найден. Районы пункта: {known}")
            return
    ids = sorted(d.id for d in districts) or None
    mode = Mode.YANDEX if source_name == "yandex" else Mode.TWOGIS
    print(f"Город: {loc.name} ({loc.region_name}) → {source_name}, slug 2gis={city.city_path}")

    pool = BrowserPool(settings.browser_profile_dir, size=windows, block_resources=settings.block_resources)
    await pool.start()
    db = Database(settings.db_path)
    try:
        store = RateStore(settings.rate_state_path)
        source = make_source(source_name, pool, store, settings)
        counters = {"found": 0, "enriched": 0}

        def on_event(e: Progress | OrgFound) -> None:
            if isinstance(e, Progress):
                if e.phase in (Phase.SEARCH, Phase.ENRICH):
                    counters["found"], counters["enriched"] = e.found, e.enriched
                    print(f"\r  фаза {e.phase.value}: найдено {e.found}, обогащено {e.enriched}"
                          f" (план {e.enrich_total}), {e.rate:.1f}", end="")
                elif e.phase is Phase.DONE:
                    print(f"\n  готово: {e.message}")

        orch = Orchestrator(source, db, enrich_workers=windows, on_event=on_event)
        spec = JobSpec(
            mode=mode,
            query=query,
            city_path=city.city_path,
            city_name=loc.name,
            country_code=loc.country_code,
            lat=loc.lat,
            lon=loc.lon,
            population=loc.population,
            area_wkb=geo.area_wkb(loc.id, ids),
            area_key=",".join(map(str, ids)) if ids else "",
            area_label=", ".join(d.name for d in districts) or None,
            enrich_policy=EnrichPolicy(policy),
            max_items=limit,
        )
        job_id = await orch.run(spec)
        from parser_maps.storage.repository import JobRepository, row_to_org

        with db.session() as s:
            rows = JobRepository(s).orgs_for_job(job_id)
            no_site = [r for r in rows if not r.has_website]
            print(f"\n  в базе: {len(rows)} организаций, без сайта: {len(no_site)}")
            for r in rows[:6]:
                o = row_to_org(r)
                ph = ", ".join(p.value for p in o.phones) or "—"
                site = o.websites[0].value if o.websites else "нет сайта"
                print(f"    {o.name[:38]:38s} {ph:28s} {site}")
    finally:
        await pool.close()


def main() -> None:
    logger.remove()

    def _sink(message: str) -> None:
        sys.stderr.write(message)

    logger.add(_sink, level="WARNING")
    setup_logging(get_settings())
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("geo")
    g.add_argument("query")
    r = sub.add_parser("run")
    r.add_argument("source", choices=["2gis", "yandex"])
    r.add_argument("city")
    r.add_argument("query")
    r.add_argument("--limit", type=int, default=40)
    r.add_argument("--policy", choices=["none", "filtered", "all"], default="all")
    r.add_argument("--windows", type=int, default=1)
    r.add_argument("--district", action="append", help="район (можно несколько раз)")
    args = ap.parse_args()

    if args.cmd == "geo":
        cmd_geo(args.query)
    elif args.cmd == "run":
        asyncio.run(
            cmd_run(
                args.source, args.city, args.query, args.limit, args.policy, args.windows, args.district
            )
        )


if __name__ == "__main__":
    main()
