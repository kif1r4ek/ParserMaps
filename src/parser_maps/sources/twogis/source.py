"""Драйвер источника 2GIS: управляет окном, пассивно читает ответы /3.0/items и /3.0/items/byid.

Запросы к API не формируем (они подписаны параметром `r`). Листаем интерфейс, ждём ответы (ADR-1, этап 0).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from urllib.parse import quote

from loguru import logger
from playwright.async_api import Response
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from parser_maps.browser.pool import BrowserPool, BrowserSession
from parser_maps.core.models import Organization, SourceName
from parser_maps.core.ratelimit import AdaptiveRateLimiter
from parser_maps.sources.twogis.parse import parse_item, parse_search_page

_SEARCH_MARKER = "catalog.api.2gis.ru/3.0/items?"
_RESPONSE_TIMEOUT = 20.0

# Страница 1 в 2GIS отрисовывается на сервере (API не вызывается), её элементы лежат
# в состоянии страницы window.initialState.data.entity.profile — с теми же полями, что и /3.0/items.
_PAGE1_JS = """() => {
  const prof = (window.initialState && window.initialState.data
    && window.initialState.data.entity && window.initialState.data.entity.profile) || {};
  return Object.values(prof).map(p => (p && p.data) ? p.data : p).filter(x => x && x.name);
}"""

# Данные одной карточки по id из состояния страницы фирмы (contact_groups и т.п.).
_CARD_STATE_JS = """(id) => {
  const prof = (window.initialState && window.initialState.data
    && window.initialState.data.entity && window.initialState.data.entity.profile) || {};
  for (const key of Object.keys(prof)) {
    const d = (prof[key] && prof[key].data) ? prof[key].data : prof[key];
    if (d && String(d.id).split('_')[0] === String(id)) return d;
  }
  return null;
}"""

# Предикат готовности карточки: профиль с contact_groups появился в состоянии (для wait_for_function).
_CARD_READY_JS = """(id) => {
  const prof = (window.initialState && window.initialState.data
    && window.initialState.data.entity && window.initialState.data.entity.profile) || {};
  for (const key of Object.keys(prof)) {
    const d = (prof[key] && prof[key].data) ? prof[key].data : prof[key];
    if (d && String(d.id).split('_')[0] === String(id)) return d.contact_groups !== undefined;
  }
  return false;
}"""


class TwoGisSource:
    name = SourceName.TWOGIS

    def __init__(self, pool: BrowserPool, limiter: AdaptiveRateLimiter | None = None) -> None:
        self.pool = pool
        self.limiter = limiter or AdaptiveRateLimiter()

    async def _read_json(self, resp: Response) -> dict | None:
        try:
            return json.loads(await resp.body())
        except Exception:
            return None

    async def _handle_captcha(self, session: BrowserSession) -> None:
        """Капча: вынести окно на экран, ждать, пока пользователь решит (исчезнет из URL)."""
        self.limiter.on_failure()
        logger.warning("Пауза на капчу — откройте окно и решите её")
        await session.bring_on_screen()
        for _ in range(600):  # до 5 минут
            await asyncio.sleep(0.5)
            if "captcha" not in session.page.url.lower():
                session.captcha_seen.clear()
                logger.info("Капча решена, продолжаем")
                return
        raise RuntimeError("Капча не решена за отведённое время")

    async def _wait_page1(self, session: BrowserSession, wait_seconds: float = 12.0) -> list[dict]:
        """Дождаться наполнения window.initialState и вернуть элементы первой страницы."""
        import time as _t

        deadline = _t.monotonic() + wait_seconds
        while _t.monotonic() < deadline:
            if session.captcha_seen.is_set():
                await self._handle_captcha(session)
                deadline = _t.monotonic() + wait_seconds
            try:
                items = await session.page.evaluate(_PAGE1_JS)
            except Exception:
                items = []
            if items:
                return items
            await asyncio.sleep(0.15)
        return []

    async def search(
        self,
        query: str,
        *,
        city_path: str,
        lat: float | None = None,  # не используется 2ГИС (ищет по слагу города)
        lon: float | None = None,
        max_items: int | None = None,
    ) -> AsyncIterator[Organization]:
        """Фаза 1: листать выдачу, отдавать организации по мере поступления.

        city_path — часть URL 2GIS, например 'moscow'. query — поисковый запрос/ниша.
        """
        queue: asyncio.Queue[list[Organization]] = asyncio.Queue()
        total: int | None = None
        seen: set[str] = set()

        async def on_resp(resp: Response) -> None:
            if _SEARCH_MARKER not in resp.url:
                return
            payload = await self._read_json(resp)
            if not payload:
                return
            code = (payload.get("meta") or {}).get("code")
            if code and code != 200:
                self.limiter.on_failure()
                return
            orgs, tot = parse_search_page(payload)
            nonlocal total
            if tot is not None:
                total = tot
            self.limiter.on_success()
            await queue.put(orgs)

        def _emit(org: Organization) -> Organization | None:
            if org.source_id in seen or not org.source_id:
                return None
            seen.add(org.source_id)
            return org

        async with self.pool.acquire() as session:
            session.on_json(on_resp)
            base = f"https://2gis.ru/{city_path}/search/{quote(query)}"
            await self.limiter.acquire()
            await session.page.goto(base, wait_until="domcontentloaded")
            if session.captcha_seen.is_set():
                await self._handle_captcha(session)

            emitted = 0
            # Страница 1 — из состояния страницы (SSR, без API-вызова).
            # Состояние наполняется JS уже после domcontentloaded (особенно на свежем профиле),
            # поэтому ждём появления профилей до чтения.
            raw_items = await self._wait_page1(session)
            for raw in raw_items:
                org = _emit(parse_item(raw))
                if org:
                    emitted += 1
                    yield org
                    if max_items and emitted >= max_items:
                        return

            # Страницы 2..N — клик по номеру, затем ожидание ответа /3.0/items
            page_no = 1
            while total is None or emitted < total:
                if session.captcha_seen.is_set():
                    await self._handle_captcha(session)
                page_no += 1
                nxt = session.page.locator(f"a[href*='/page/{page_no}']").first
                if not await nxt.count():
                    logger.info("Ссылка на страницу {} не найдена — конец выдачи", page_no)
                    break
                await self.limiter.acquire()
                await nxt.click()
                try:
                    orgs = await asyncio.wait_for(queue.get(), timeout=_RESPONSE_TIMEOUT)
                except TimeoutError:
                    logger.info("Нет ответа для страницы {} — останавливаюсь", page_no)
                    break
                for raw_org in orgs:
                    org = _emit(raw_org)
                    if org:
                        emitted += 1
                        yield org
                        if max_items and emitted >= max_items:
                            return

        logger.info("2GIS поиск '{}' завершён: {} организаций (total={})", query, emitted, total)

    async def enrich(self, org: Organization) -> Organization:
        """Фаза 2: открыть карточку, дополнить телефоны/сайт/email/соцсети/описание.

        Карточка 2GIS отрисовывается на сервере: contact_groups лежат в состоянии страницы
        window.initialState.data.entity.profile[id].data (API /items/byid при прямом переходе не вызывается).
        """
        if org.enriched:
            return org
        async with self.pool.acquire() as session:
            await self.limiter.acquire()
            await session.page.goto(org.card_url, wait_until="domcontentloaded")
            if session.captcha_seen.is_set():
                await self._handle_captcha(session)
            # Ждём появления профиля с contact_groups (опрос каждые 100 мс, возврат сразу по готовности).
            raw = None
            try:
                await session.page.wait_for_function(
                    _CARD_READY_JS, arg=org.source_id, timeout=_RESPONSE_TIMEOUT * 1000, polling=100
                )
            except PlaywrightTimeoutError:
                logger.debug("Карточка {} не наполнилась за таймаут", org.source_id)
            raw = await session.page.evaluate(_CARD_STATE_JS, org.source_id)

        if not raw:
            logger.warning("Нет данных карточки для {}", org.source_id)
            return org
        card = parse_item(raw)
        self.limiter.on_success()
        # сохраняем координаты/рубрики из списка, если в карточке их нет
        card.lat = card.lat or org.lat
        card.lon = card.lon or org.lon
        if not card.rubrics:
            card.rubrics = org.rubrics
        return card
