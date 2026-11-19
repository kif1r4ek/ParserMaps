"""Браузерный пул: постоянный профиль Chromium, окно за пределами экрана, перехват JSON-ответов.

По итогам этапа 0 (docs/SPIKE_0.md): headless ловит капчу/`limited`, поэтому работаем обычным окном,
вынесенным за пределы экрана. Запросы к API не формируем сами — управляем интерфейсом и пассивно
читаем ответы через подписку на событие `response`.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from loguru import logger
from playwright.async_api import BrowserContext, Page, Playwright, Response, async_playwright

# Типы ресурсов, которые не нужны для сбора данных (ускоряет и разгружает CPU)
_BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}
# Подстроки хостов аналитики/рекламы/тайлов карты — тоже блокируем
_BLOCKED_HOST_HINTS = (
    "mc.yandex.ru",
    "/recaptcha/",  # не блокируем сам виджет капчи на captcha.*, только ресурсы reCAPTCHA
    "google-analytics",
    "googletagmanager",
    "doubleclick",
    "core-renderer-tiles",  # тайлы карты Яндекса
    "tile0.maps.2gis",
    "tile1.maps.2gis",
    "tile2.maps.2gis",
    "tile3.maps.2gis",
)

# Размер области страницы (px). От него зависит, какую площадь карты покрывает один «квадрат» поиска.
VIEWPORT_W, VIEWPORT_H = 1400, 900
# Далеко за пределами любого экрана
_OFFSCREEN_ARGS = ["--window-position=-32000,-32000", f"--window-size={VIEWPORT_W},{VIEWPORT_H}"]

_CLOSE_TIMEOUT = 15.0  # с

ResponseHandler = Callable[[Response], Awaitable[None]]


class BrowserSession:
    """Одно окно (persistent context + страница) с перехватом ответов."""

    def __init__(self, context: BrowserContext, page: Page, *, block_resources: bool) -> None:
        self.context = context
        self.page = page
        self._block_resources = block_resources
        self._handlers: list[ResponseHandler] = []
        self.captcha_seen = asyncio.Event()

    async def _route(self, route) -> None:  # type: ignore[no-untyped-def]
        req = route.request
        if self._block_resources and req.resource_type in _BLOCKED_RESOURCE_TYPES:
            await route.abort()
            return
        url = req.url
        if self._block_resources and any(h in url for h in _BLOCKED_HOST_HINTS):
            await route.abort()
            return
        await route.continue_()

    async def _on_response(self, resp: Response) -> None:
        if "captcha" in resp.url.lower() or "showcaptcha" in resp.url.lower():
            if not self.captcha_seen.is_set():
                logger.warning("Обнаружена капча: {}", resp.url[:120])
                self.captcha_seen.set()
        for h in self._handlers:
            try:
                await h(resp)
            except Exception as exc:  # обработчик не должен ронять сессию
                logger.exception("Ошибка обработчика ответа: {}", exc)

    def on_json(self, handler: ResponseHandler) -> None:
        """Подписать обработчик на каждый ответ (handler сам решает, интересен ли URL)."""
        self._handlers.append(handler)

    def off_json(self, handler: ResponseHandler) -> None:
        """Отписать обработчик (иначе он продолжит реагировать на ответы следующих задач в этом окне)."""
        if handler in self._handlers:
            self._handlers.remove(handler)

    async def setup(self) -> None:
        await self.context.route("**/*", self._route)
        self.page.on("response", lambda r: asyncio.create_task(self._on_response(r)))

    async def bring_on_screen(self) -> None:
        """Переместить окно на экран (для ручного решения капчи)."""
        try:
            await self.page.bring_to_front()
            session = await self.context.new_cdp_session(self.page)
            win = await session.send("Browser.getWindowForTarget")
            await session.send(
                "Browser.setWindowBounds",
                {"windowId": win["windowId"], "bounds": {"left": 80, "top": 80}},
            )
        except Exception as exc:
            logger.debug("Не удалось вынести окно на экран: {}", exc)


class BrowserPool:
    """Пул окон Chromium с общим постоянным профилем.

    Профиль один (cookies общие), но Playwright разрешает только один persistent context на
    user-data-dir. Поэтому для параллелизма используем несколько вкладок (pages) в одном контексте.
    """

    def __init__(self, profile_dir: Path, *, size: int = 1, block_resources: bool = True) -> None:
        self.profile_dir = profile_dir
        self.size = size
        self.block_resources = block_resources
        self._pw: Playwright | None = None
        self._context: BrowserContext | None = None
        self._sessions: list[BrowserSession] = []
        self._free: asyncio.Queue[BrowserSession] = asyncio.Queue()

    async def start(self) -> None:
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self._pw = await async_playwright().start()
        self._context = await self._pw.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            headless=False,
            args=_OFFSCREEN_ARGS,
            locale="ru-RU",
            viewport={"width": VIEWPORT_W, "height": VIEWPORT_H},
        )
        # первая вкладка создаётся автоматически
        pages = self._context.pages or [await self._context.new_page()]
        base = pages[0]
        for i in range(self.size):
            page = base if i == 0 else await self._context.new_page()
            sess = BrowserSession(self._context, page, block_resources=self.block_resources)
            await sess.setup()
            self._sessions.append(sess)
            self._free.put_nowait(sess)
        logger.info("Браузерный пул запущен: {} окно(окон), профиль {}", self.size, self.profile_dir)

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[BrowserSession]:
        sess = await self._free.get()
        try:
            yield sess
        finally:
            self._free.put_nowait(sess)

    @property
    def sessions(self) -> list[BrowserSession]:
        return list(self._sessions)

    async def close(self) -> None:
        """Закрыть окна и драйвер. Не зависает дольше _CLOSE_TIMEOUT (иначе «Стоп» ждал бы браузер)."""
        timeout = _CLOSE_TIMEOUT
        if self._context:
            try:
                await asyncio.wait_for(self._context.close(), timeout=timeout)
            except Exception as exc:  # noqa: BLE001 — таймаут/закрытое окно: драйвер добьёт процесс
                logger.warning("Контекст браузера не закрылся штатно: {}", exc)
            self._context = None
        if self._pw:
            try:
                await asyncio.wait_for(self._pw.stop(), timeout=timeout)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Драйвер Playwright не остановился штатно: {}", exc)
            self._pw = None
        logger.info("Браузерный пул остановлен")
