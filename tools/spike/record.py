"""Спайк этапа 0: открывает поиск на карте, листает выдачу и записывает все JSON-ответы.

Результат (содержит реальные данные!) пишется в tools/spike/out/ — каталог в .gitignore.

    uv run python tools/spike/record.py 2gis --city moscow --query "кафе" --pages 5
    uv run python tools/spike/record.py yandex --city "213/moscow" --query "кафе" --pages 10
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

from playwright.async_api import Page, Response, async_playwright

OUT = Path(__file__).parent / "out"
BLOCK_TYPES = {"image", "media", "font"}
CAPTCHA_MARKERS = ("showcaptcha", "smartcaptcha", "captcha")


class Recorder:
    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self.n = 0
        self.index = (run_dir / "index.jsonl").open("w", encoding="utf-8")
        self.captcha_hits: list[str] = []
        self.t0 = time.monotonic()

    async def on_response(self, resp: Response) -> None:
        url = resp.url
        if any(m in url.lower() for m in CAPTCHA_MARKERS):
            self.captcha_hits.append(url)
        ct = resp.headers.get("content-type", "")
        if "json" not in ct and "javascript" not in ct:
            return
        if "javascript" in ct and "callback" not in url:  # пропускаем бандлы, оставляем JSONP
            return
        try:
            body = await resp.body()
        except Exception:
            return
        self.n += 1
        name = f"{self.n:04d}.json"
        (self.run_dir / name).write_bytes(body)
        parts = urlsplit(url)
        self.index.write(
            json.dumps(
                {
                    "i": self.n,
                    "t": round(time.monotonic() - self.t0, 2),
                    "status": resp.status,
                    "host": parts.netloc,
                    "path": parts.path,
                    "query": parts.query,
                    "size": len(body),
                    "file": name,
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        self.index.flush()


async def route_filter(route) -> None:  # type: ignore[no-untyped-def]
    if route.request.resource_type in BLOCK_TYPES:
        await route.abort()
    else:
        await route.continue_()


async def run_2gis(page: Page, city: str, query: str, pages: int) -> None:
    base = f"https://2gis.ru/{city}/search/{quote(query)}"
    await page.goto(base, wait_until="domcontentloaded")
    await page.wait_for_timeout(4000)
    for p in range(2, pages + 1):
        nxt = page.locator(f"a[href*='/page/{p}']").first
        if not await nxt.count():
            print(f"pagination link for page {p} not found")
            break
        await nxt.click()
        await page.wait_for_timeout(2500)
    # одна карточка — чтобы посмотреть, что грузится при открытии организации
    link = page.locator("a[href*='/firm/']").first
    if await link.count():
        await link.click()
        await page.wait_for_timeout(4000)


async def run_yandex(page: Page, city: str, query: str, pages: int) -> None:
    await page.goto(f"https://yandex.ru/maps/{city}/search/{quote(query)}/", wait_until="domcontentloaded")
    await page.wait_for_timeout(5000)
    for _ in range(pages):
        scrolled = await page.evaluate(
            """() => {
                const el = document.querySelector('.scroll__container');
                if (!el) return false;
                el.scrollTop = el.scrollHeight;
                return true;
            }"""
        )
        if not scrolled:
            break
        await page.wait_for_timeout(2500)
    item = page.locator(".search-snippet-view").first
    if await item.count():
        await item.click()
        await page.wait_for_timeout(4000)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("source", choices=["2gis", "yandex"])
    ap.add_argument("--city", required=True)
    ap.add_argument("--query", required=True)
    ap.add_argument("--pages", type=int, default=5)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--offscreen", action="store_true", help="обычное окно за пределами экрана")
    ap.add_argument("--headless-new", action="store_true", help="полный Chromium в фоне (channel=chromium)")
    args = ap.parse_args()

    run_dir = OUT / f"{args.source}_{time.strftime('%Y%m%d_%H%M%S')}"
    run_dir.mkdir(parents=True)
    rec = Recorder(run_dir)

    async with async_playwright() as pw:
        kw: dict = {"headless": not (args.headed or args.offscreen)}
        if args.offscreen:
            kw["args"] = ["--window-position=-32000,-32000"]
        if args.headless_new:
            kw["channel"] = "chromium"
        browser = await pw.chromium.launch(**kw)
        ctx = await browser.new_context(locale="ru-RU", viewport={"width": 1400, "height": 900})
        await ctx.route("**/*", route_filter)
        page = await ctx.new_page()
        page.on("response", rec.on_response)
        runner = run_2gis if args.source == "2gis" else run_yandex
        await runner(page, args.city, args.query, args.pages)
        await page.screenshot(path=str(run_dir / "final.png"))
        (run_dir / "final_url.txt").write_text(page.url, encoding="utf-8")
        await browser.close()

    summary = {
        "json_responses": rec.n,
        "elapsed_s": round(time.monotonic() - rec.t0, 1),
        "captcha_hits": rec.captcha_hits[:5],
        "dir": str(run_dir),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
