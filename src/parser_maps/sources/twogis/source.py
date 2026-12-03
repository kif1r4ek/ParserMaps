"""Драйвер источника 2GIS: управляет окном, пассивно читает ответы /3.0/items и /3.0/items/byid.

Запросы к API не формируем (они подписаны параметром `r`). Листаем интерфейс, ждём ответы (ADR-1, этап 0).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import replace
from urllib.parse import quote

from loguru import logger
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Response
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from parser_maps.browser.pool import BrowserPool, BrowserSession
from parser_maps.core.models import Organization, Place, SourceName
from parser_maps.core.ratelimit import AdaptiveRateLimiter
from parser_maps.geo.area import load_area
from parser_maps.geo.country import country_area
from parser_maps.sources.twogis.locality import (
    ProjectCache,
    TwoGisProject,
    coords_url,
    country_project_aliases,
    domain_for,
    item_in_locality,
    project_from_url,
)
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

    def __init__(
        self,
        pool: BrowserPool,
        limiter: AdaptiveRateLimiter | None = None,
        *,
        projects: ProjectCache | None = None,
    ) -> None:
        self.pool = pool
        self.limiter = limiter or AdaptiveRateLimiter()
        self.projects = projects or ProjectCache(None)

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

    async def _dismiss_onboarding(self, session: BrowserSession) -> bool:
        """Закрыть подсказку 2ГИС об ИИ: её подложка перекрывает пагинацию."""
        popover = session.page.locator("#popover")
        if not await popover.get_by_text("ИИ поможет исследовать город", exact=True).is_visible():
            return False
        await popover.get_by_role("button", name="Скрыть", exact=True).click(timeout=3000)
        logger.debug("2GIS: закрыта подсказка об ИИ")
        return True

    async def _resolve_project(
        self,
        session: BrowserSession,
        *,
        city_path: str,
        country_code: str,
        lat: float | None,
        lon: float | None,
    ) -> TwoGisProject:
        """Проект 2GIS, покрывающий пункт: по координатам (с кэшем), иначе — догадка city_path."""
        domain = domain_for(country_code)
        fallback = TwoGisProject(domain, city_path)
        if lat is None or lon is None:
            return fallback
        key = ProjectCache.key(country_code, lat, lon)
        cached = self.projects.get(key)
        if cached:
            return cached
        await self.limiter.acquire()
        await session.page.goto(coords_url(domain, lat, lon), wait_until="domcontentloaded")
        if session.captcha_seen.is_set():
            await self._handle_captcha(session)
        # Перенаправление на проект выполняет клиентский JS — ждём, пока в пути появится слаг.
        for _ in range(50):
            project = project_from_url(session.page.url)
            if project:
                self.projects.set(key, project)
                logger.info("2GIS: пункт {} → проект {}", key, project.base_url)
                return project
            await asyncio.sleep(0.2)
        logger.warning("2GIS: не удалось определить проект по координатам, беру {}", city_path)
        return fallback

    async def _search_country(
        self, query: str, place: Place, max_items: int | None
    ) -> AsyncGenerator[Organization, None]:
        aliases = country_project_aliases(place.country_code)
        boundary = country_area(place.country_code)
        seen: set[str] = set()
        succeeded = 0
        for index, alias in enumerate(aliases, 1):
            logger.info("2GIS: страна {}, {} из {}, {}", place.country_code, index, len(aliases), alias)
            project = replace(
                place, city_path=alias, name=None, lat=None, lon=None, area_wkb=None, whole_country=False
            )
            try:
                async with aclosing(self.search(query, place=project)) as results:
                    async for org in results:
                        if org.source_id in seen:
                            continue
                        if org.lat is not None and org.lon is not None:
                            if not boundary.contains(org.lat, org.lon):
                                continue
                        seen.add(org.source_id)
                        yield org
                        if max_items and len(seen) >= max_items:
                            return
                succeeded += 1
            except PlaywrightError as exc:
                logger.warning("2GIS: не удалось собрать {}: {}", alias, exc)
        if succeeded == 0:
            raise RuntimeError(f"2ГИС: не удалось собрать выдачу по стране {place.country_code}")

    async def search(
        self,
        query: str,
        *,
        place: Place,
        max_items: int | None = None,
    ) -> AsyncGenerator[Organization, None]:
        """Фаза 1: листать выдачу, отдавать организации по мере поступления.

        place.city_path — догадка слага по имени пункта ('moscow'). Если проект по координатам другой
        (посёлок/село в проекте соседнего города), ищем «{query} {place.name}» в проекте и
        оставляем только организации этого пункта.
        """
        if place.whole_country:
            async with aclosing(self._search_country(query, place, max_items)) as results:
                async for org in results:
                    yield org
            return

        city_path, city_name, lat, lon = place.city_path, place.name, place.lat, place.lon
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

        async with self.pool.acquire() as session:
            session.on_json(on_resp)
            try:
                project = await self._resolve_project(
                    session, city_path=city_path, country_code=place.country_code, lat=lat, lon=lon
                )
                inner = project.slug != city_path and bool(city_name)
                text = f"{query} {city_name}" if inner else query

                # Граница города/выбранных районов (OSM): 2ГИС ищет по всему проекту, отсекаем лишнее.
                polygon = load_area(place.area_wkb) if place.area_wkb else None

                def accept(org: Organization) -> bool:
                    if not org.source_id or org.source_id in seen:
                        return False
                    seen.add(org.source_id)
                    if project.domain != "ru":  # ссылка на карточку в домене страны (2gis.kz/2gis.by)
                        org.card_url = f"https://2gis.{project.domain}/firm/{org.source_id}"
                    if polygon and org.lat is not None and org.lon is not None:
                        return polygon.contains(org.lat, org.lon)  # граница точнее фильтра по пункту
                    if inner and city_name:
                        return item_in_locality(org.raw or {}, name=city_name, lat=lat, lon=lon)
                    return True

                if inner:
                    logger.info("2GIS: «{}» внутри проекта {} — фильтр по пункту", city_name, project.slug)
                base = f"{project.base_url}/search/{quote(text)}"
                await self.limiter.acquire()
                await session.page.goto(base, wait_until="domcontentloaded")
                if session.captcha_seen.is_set():
                    await self._handle_captcha(session)

                received = 0  # элементов выдачи (включая отсеянные фильтром пункта)
                emitted = 0
                # Страница 1 — из состояния страницы (SSR, без API-вызова).
                # Состояние наполняется JS уже после domcontentloaded (особенно на свежем профиле),
                # поэтому ждём появления профилей до чтения.
                raw_items = await self._wait_page1(session)
                for raw in raw_items:
                    received += 1
                    org = parse_item(raw)
                    if accept(org):
                        emitted += 1
                        yield org
                        if max_items and emitted >= max_items:
                            return

                # Страницы 2..N — клик по номеру, затем ожидание ответа /3.0/items
                page_no = 1
                while total is None or received < total:
                    if session.captcha_seen.is_set():
                        await self._handle_captcha(session)
                    page_no += 1
                    nxt = session.page.locator(f"a[href*='/page/{page_no}']").first
                    if not await nxt.count():
                        logger.info("Ссылка на страницу {} не найдена — конец выдачи", page_no)
                        break
                    await self.limiter.acquire()
                    await self._dismiss_onboarding(session)
                    try:
                        await nxt.click(timeout=5000)
                    except PlaywrightTimeoutError:
                        # Подсказка может появиться уже во время первого клика.
                        if not await self._dismiss_onboarding(session):
                            raise
                        await nxt.click(timeout=5000)
                    try:
                        orgs = await asyncio.wait_for(queue.get(), timeout=_RESPONSE_TIMEOUT)
                    except TimeoutError:
                        logger.info("Нет ответа для страницы {} — останавливаюсь", page_no)
                        break
                    for org in orgs:
                        received += 1
                        if accept(org):
                            emitted += 1
                            yield org
                            if max_items and emitted >= max_items:
                                return
            finally:
                session.off_json(on_resp)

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
        # ссылка (в домене страны), координаты и рубрики — из списка, если в карточке их нет
        card.card_url = org.card_url
        card.lat = card.lat or org.lat
        card.lon = card.lon or org.lon
        if not card.rubrics:
            card.rubrics = org.rubrics
        return card
