"""Драйвер источника Яндекс Карт: поиск квадратами по области пункта, перехват ответов.

Список `/maps/api/search` уже содержит телефоны, сайты, часы, координаты, соцсети (этап 3).
Поэтому фаза 2 для Яндекса нужна только ради «Об организации»/email (best-effort).

Полнота (ADR-3, sources/yandex/tiling.py): без ограничения области лента Яндекса обрывается на ~700
организациях, поэтому пункт покрывается квадратами (?ll=…&z=…), насыщенные квадраты делятся на 4.
Первая страница каждой выдачи (~25 организаций) приходит в <script class="state-view"> вместе
со страницей, а не ответом API — её читаем из состояния страницы, остальное ловим при прокрутке.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import deque
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import quote

from loguru import logger
from playwright.async_api import Response

from parser_maps.browser.pool import BrowserPool, BrowserSession
from parser_maps.core.models import Organization, Place, SourceName
from parser_maps.core.ratelimit import AdaptiveRateLimiter
from parser_maps.geo.area import Area, load_area
from parser_maps.geo.country import country_area
from parser_maps.sources.yandex.parse import parse_search_page, parse_state
from parser_maps.sources.yandex.tiling import (
    MAX_Z,
    SPLIT_AT,
    BBox,
    Tile,
    cover,
    cover_country,
    looks_dense,
    seed_bbox,
    split,
    tile_intersects,
)

_SEARCH_MARKER = "/maps/api/search"
_SCROLL_JS = "() => { const el = document.querySelector('.scroll__container'); if (el) el.scrollTop = el.scrollHeight; return !!el; }"  # noqa: E501
_STATE_JS = (
    "() => { const s = document.querySelector('script.state-view'); return s ? s.textContent : null; }"
)
_CANONICAL_RE = re.compile(r"/maps/(\d+)/([^/]+)/")
_MAX_IDLE_SCROLLS = 3  # столько прокруток без новых организаций = конец квадрата
_LAST_PAGE_MAX = 10  # страница API с меньшим числом организаций — последняя (полная ≈ 25)
_SCROLL_WAIT = 1.5  # с — пауза после прокрутки (ответ API приходит за ~0.5–1 с)
_STATE_TIMEOUT = 10.0


class YandexSource:
    name = SourceName.YANDEX

    def __init__(
        self, pool: BrowserPool, limiter: AdaptiveRateLimiter | None = None, *, search_windows: int = 1
    ) -> None:
        self.pool = pool
        self.limiter = limiter or AdaptiveRateLimiter()
        self.search_windows = max(1, search_windows)

    async def _read_json(self, resp: Response) -> dict | None:
        try:
            return json.loads(await resp.body())
        except Exception:
            return None

    async def _handle_captcha(self, session: BrowserSession) -> None:
        self.limiter.on_failure()
        logger.warning("Яндекс: капча — откройте окно и решите её")
        await session.bring_on_screen()
        for _ in range(600):
            await asyncio.sleep(0.5)
            if "captcha" not in session.page.url.lower() and "/showcaptcha" not in session.page.url.lower():
                session.captcha_seen.clear()
                return
        raise RuntimeError("Капча Яндекса не решена за отведённое время")

    async def _goto(self, session: BrowserSession, url: str) -> None:
        await self.limiter.acquire()
        await session.page.goto(url, wait_until="domcontentloaded")
        if session.captcha_seen.is_set():
            await self._handle_captcha(session)

    async def _read_state(self, session: BrowserSession) -> dict[str, Any] | None:
        """JSON состояния страницы (state-view) — в нём первая страница выдачи и границы области."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _STATE_TIMEOUT
        while loop.time() < deadline:
            if session.captcha_seen.is_set():
                await self._handle_captcha(session)
            try:
                text = await session.page.evaluate(_STATE_JS)
                if text:
                    return json.loads(text)
            except Exception:  # noqa: BLE001 — страница ещё грузится/перенаправляется
                pass
            await asyncio.sleep(0.2)
        logger.debug("Яндекс: state-view не найден на {}", session.page.url[:120])
        return None

    async def _canonical(
        self, session: BrowserSession, query: str, lat: float | None, lon: float | None
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Канонический адрес поиска в городе (/maps/{gid}/{slug}/search/…/) и состояние страницы.

        Шаг 1: по координатам Яндекс перенаправляет на адрес города — если точка лежит в его границах.
        Шаг 2: прямой заход на канонический адрес (этап 3: так выдача стабильно с контактами).
        Посёлки вне городов (Колывань) не перенаправляются: тогда возвращаем None и состояние
        страницы шага 1 — квадраты строятся в неканоническом режиме /maps/?ll=…&mode=search&text=…
        (замер 2026-11-19: контакты в нём те же). Общий адрес /maps/search/{q}/ без gid — это 404.
        """
        if lat is None or lon is None:
            return None, None
        await self._goto(session, f"https://yandex.ru/maps/?ll={lon},{lat}&z=12&text={quote(query)}")
        for _ in range(25):  # перенаправление делает клиентский JS
            m = _CANONICAL_RE.search(session.page.url)
            if m:
                base = f"https://yandex.ru/maps/{m.group(1)}/{m.group(2)}/search/{quote(query)}/"
                await self._goto(session, base)
                return base, await self._read_state(session)
            await asyncio.sleep(0.2)
        logger.info("Яндекс: пункт вне границ города — квадраты в режиме поиска по координатам")
        return None, await self._read_state(session)

    @staticmethod
    def _tile_url(base: str | None, query: str, tile: Tile) -> str:
        ll = f"ll={tile.lon:.6f}%2C{tile.lat:.6f}&z={tile.z}"
        if base:
            return f"{base}?{ll}"
        return f"https://yandex.ru/maps/?{ll}&mode=search&text={quote(query)}"

    async def _scan_tile(
        self,
        session: BrowserSession,
        url: str,
        tile: Tile,
        out: asyncio.Queue[Organization | None],
    ) -> bool:
        """Собрать квадрат. Возвращает True, если он насыщен (упёрся в потолок) и его надо делить."""
        api: asyncio.Queue[list[Organization]] = asyncio.Queue()
        last_page = False

        async def on_resp(resp: Response) -> None:
            if _SEARCH_MARKER not in resp.url:
                return
            payload = await self._read_json(resp)
            if not payload:
                return
            orgs, _ = parse_search_page(payload)
            nonlocal last_page
            raw_items = (payload.get("data") or {}).get("items") or []
            if len(raw_items) < _LAST_PAGE_MAX:
                last_page = True  # короткая страница (всех типов) — выдача квадрата закончилась
            self.limiter.on_success()
            if orgs:
                await api.put(orgs)

        session.on_json(on_resp)
        try:
            await self._goto(session, url)
            state = await self._read_state(session)
            first, _ = parse_state(state) if state else ([], None)
            if state:
                self.limiter.on_success()
            for org in first:
                await out.put(org)
            # Первая страница (SSR) собирается сервером по своему окну вокруг точки, а прокрутка — по
            # видимой области квадрата: короткая первая страница ещё не значит, что квадрат пуст.
            count = len(first)
            coords = [(o.lat, o.lon) for o in first if o.lat is not None and o.lon is not None]
            if looks_dense(tile, coords):
                return True  # по первой странице видно, что упрёмся в потолок — делим сразу
            idle = 0
            while True:
                if session.captcha_seen.is_set():
                    await self._handle_captcha(session)
                await self.limiter.acquire()
                await session.page.evaluate(_SCROLL_JS)
                await asyncio.sleep(_SCROLL_WAIT)
                got = 0
                while not api.empty():
                    batch = api.get_nowait()
                    got += len(batch)
                    for org in batch:
                        await out.put(org)
                count += got
                if count >= SPLIT_AT:
                    return True
                if last_page:
                    return False
                idle = idle + 1 if got == 0 else 0
                if idle >= _MAX_IDLE_SCROLLS:
                    return False
        finally:
            session.off_json(on_resp)

    async def search(
        self,
        query: str,
        *,
        place: Place,
        max_items: int | None = None,
    ) -> AsyncGenerator[Organization, None]:
        lat, lon = place.lat, place.lon
        base: str | None = None
        first: list[Organization] = []
        seen: set[str] = set()
        emitted = 0
        keep: BBox | None = None
        polygon: Area | None = None

        if place.whole_country:
            polygon = country_area(place.country_code)
            tiles = cover_country(polygon)
            logger.info("Яндекс: страна {}, стартовых квадратов {}", place.country_code, len(tiles))
        else:
            async with self.pool.acquire() as session:
                base, state = await self._canonical(session, query, lat, lon)
            first, _ = parse_state(state) if state else ([], None)
            if lat is None or lon is None:
                logger.warning("Яндекс: нет координат пункта — только первая страница выдачи")
                for org in first:
                    if org.source_id not in seen:
                        seen.add(org.source_id)
                        yield org
                return
            polygon = load_area(place.area_wkb) if place.area_wkb else None
            bounds = BBox(*polygon.bounds) if polygon else seed_bbox(lat, lon, place.population)
            keep = bounds.expand(0.15)
            seeds = cover(bounds)
            tiles = [t for t in seeds if polygon is None or tile_intersects(polygon, t)] or seeds[:1]
            logger.info(
                "Яндекс: область {:.1f}×{:.1f} км, стартовых квадратов {}, окон поиска {}",
                bounds.width_km, bounds.height_km, len(tiles), self.search_windows,
            )

        def useful(tile: Tile) -> bool:
            return polygon is None or tile_intersects(polygon, tile)

        def accept(org: Organization) -> bool:
            if not org.source_id or org.source_id in seen:
                return False
            if org.lat is not None and org.lon is not None:
                if polygon is not None and not polygon.contains(org.lat, org.lon):
                    return False
                if polygon is None and keep is not None and not keep.contains(org.lat, org.lon):
                    return False
            elif place.whole_country:
                return False
            seen.add(org.source_id)
            return True

        for org in first:
            if accept(org):
                emitted += 1
                yield org
                if max_items and emitted >= max_items:
                    return

        out: asyncio.Queue[Organization | None] = asyncio.Queue()
        pending: deque[Tile] = deque(tiles)
        changed = asyncio.Event()
        stats = {"active": 0, "done": 0, "split": 0, "failed": 0}

        async def take() -> Tile | None:
            while True:
                if pending:
                    stats["active"] += 1
                    return pending.popleft()
                if stats["active"] == 0:
                    return None
                changed.clear()
                await changed.wait()

        async def worker() -> None:
            while (tile := await take()) is not None:
                children: list[Tile] = []
                try:
                    async with self.pool.acquire() as session:
                        url = self._tile_url(base, query, tile)
                        saturated = await self._scan_tile(session, url, tile, out)
                    if saturated and tile.z < MAX_Z:
                        children = [c for c in split(tile) if useful(c)]
                        stats["split"] += 1
                    stats["done"] += 1
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 — один квадрат не должен ронять задачу
                    stats["failed"] += 1
                    logger.warning("Яндекс: квадрат {} не собран: {}", tile, exc)
                finally:
                    pending.extend(children)
                    stats["active"] -= 1
                    changed.set()

        async def run_all() -> None:
            await asyncio.gather(*(worker() for _ in range(self.search_windows)))
            await out.put(None)

        runner = asyncio.create_task(run_all())
        try:
            while (item := await out.get()) is not None:
                if accept(item):
                    emitted += 1
                    yield item
                    if max_items and emitted >= max_items:
                        logger.info("Яндекс: достигнут лимит {}", max_items)
                        return
            if place.whole_country and stats["failed"] and not stats["done"]:
                raise RuntimeError(f"Яндекс Карты: не удалось собрать выдачу по стране {place.country_code}")
            if runner.done() and runner.exception():
                raise runner.exception()  # type: ignore[misc]
        finally:
            runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)
            logger.info(
                "Яндекс поиск '{}' завершён: {} организаций; квадратов {} (делений {}, ошибок {})",
                query, emitted, stats["done"], stats["split"], stats["failed"],
            )

    async def enrich(self, org: Organization) -> Organization:
        """Фаза 2 (best-effort): открыть карточку и попытаться добыть «Об организации».

        Основные поля (телефоны, сайт, часы, соцсети) уже есть из списка, поэтому при неуспехе
        возвращаем организацию как есть, пометив её обогащённой.
        """
        if org.enriched:
            return org
        try:
            async with self.pool.acquire() as session:
                await self.limiter.acquire()
                await session.page.goto(org.card_url, wait_until="domcontentloaded")
                if session.captcha_seen.is_set():
                    await self._handle_captcha(session)
                await asyncio.sleep(1.5)
                about = await session.page.evaluate(
                    "() => { const el = document.querySelector('.business-summary-view__text')"
                    " || document.querySelector('[class*=about]'); return el ? el.innerText : null; }"
                )
                if about and len(about.strip()) > 1:
                    org.description = about.strip()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Яндекс enrich {}: {}", org.source_id, exc)
        org.enriched = True
        return org
