"""Драйвер источника Яндекс Карт: поиск по координатам пункта, прокрутка списка, перехват ответов.

Список `/maps/api/search` уже содержит телефоны, сайты, часы, координаты, соцсети (этап 3).
Поэтому фаза 2 для Яндекса нужна только ради «Об организации»/email (best-effort).
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncGenerator
from urllib.parse import quote

from loguru import logger
from playwright.async_api import Response

from parser_maps.browser.pool import BrowserPool, BrowserSession
from parser_maps.core.models import Organization, SourceName
from parser_maps.core.ratelimit import AdaptiveRateLimiter
from parser_maps.sources.yandex.parse import parse_search_page

_SEARCH_MARKER = "/maps/api/search"
_SCROLL_JS = "() => { const el = document.querySelector('.scroll__container'); if (el) el.scrollTop = el.scrollHeight; return !!el; }"  # noqa: E501
_CANONICAL_RE = re.compile(r"/maps/(\d+)/([^/]+)/")
_MAX_IDLE_SCROLLS = 3  # столько прокруток без новых организаций = конец


class YandexSource:
    name = SourceName.YANDEX

    def __init__(self, pool: BrowserPool, limiter: AdaptiveRateLimiter | None = None) -> None:
        self.pool = pool
        self.limiter = limiter or AdaptiveRateLimiter()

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

    async def _canonical_search_url(self, session: BrowserSession, query: str, lat, lon) -> str:
        """Шаг 1: по координатам получить канонический адрес города (gid/slug)."""
        if lat is None or lon is None:
            # без координат — общий поиск (центр по умолчанию)
            return f"https://yandex.ru/maps/search/{quote(query)}/"
        await self.limiter.acquire()
        await session.page.goto(
            f"https://yandex.ru/maps/?ll={lon},{lat}&z=12&text={quote(query)}",
            wait_until="domcontentloaded",
        )
        await asyncio.sleep(2.5)
        if session.captcha_seen.is_set():
            await self._handle_captcha(session)
        m = _CANONICAL_RE.search(session.page.url)
        if m:
            return f"https://yandex.ru/maps/{m.group(1)}/{m.group(2)}/search/{quote(query)}/"
        return f"https://yandex.ru/maps/search/{quote(query)}/"

    async def search(
        self,
        query: str,
        *,
        city_path: str,
        city_name: str | None = None,  # не используется: Яндекс ищет по координатам пункта
        country_code: str = "RU",
        lat: float | None = None,
        lon: float | None = None,
        max_items: int | None = None,
    ) -> AsyncGenerator[Organization, None]:
        queue: asyncio.Queue[list[Organization]] = asyncio.Queue()
        total: int | None = None

        async def on_resp(resp: Response) -> None:
            if _SEARCH_MARKER not in resp.url:
                return
            payload = await self._read_json(resp)
            if not payload:
                return
            orgs, tot = parse_search_page(payload)
            nonlocal total
            if tot is not None:
                total = tot
            if orgs:
                self.limiter.on_success()
                await queue.put(orgs)

        async with self.pool.acquire() as session:
            session.on_json(on_resp)
            try:
                canonical = await self._canonical_search_url(session, query, lat, lon)
                # Шаг 2: прямой канонический заход (здесь выдача приходит с телефонами и сайтами)
                await self.limiter.acquire()
                await session.page.goto(canonical, wait_until="domcontentloaded")
                if session.captcha_seen.is_set():
                    await self._handle_captcha(session)
                await asyncio.sleep(2.0)

                seen: set[str] = set()
                emitted = 0
                idle = 0
                # первый ответ часто приходит сам после загрузки; дальше — по прокрутке
                while True:
                    if session.captcha_seen.is_set():
                        await self._handle_captcha(session)
                    # забрать всё, что уже в очереди
                    drained = 0
                    while not queue.empty():
                        for org in queue.get_nowait():
                            if org.source_id in seen:
                                continue
                            seen.add(org.source_id)
                            drained += 1
                            emitted += 1
                            yield org
                            if max_items and emitted >= max_items:
                                logger.info("Яндекс: достигнут лимит {}", max_items)
                                return
                    if total is not None and emitted >= total:
                        break
                    idle = idle + 1 if drained == 0 else 0
                    if idle >= _MAX_IDLE_SCROLLS:
                        break
                    await self.limiter.acquire()
                    has_list = await session.page.evaluate(_SCROLL_JS)
                    if not has_list:
                        # контейнер ещё не отрисован — подождём ответа
                        try:
                            batch = await asyncio.wait_for(queue.get(), timeout=8.0)
                            await queue.put(batch)
                        except TimeoutError:
                            break
                    await asyncio.sleep(2.0)
            finally:
                session.off_json(on_resp)

        logger.info("Яндекс поиск '{}' завершён: {} организаций (total={})", query, emitted, total)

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
