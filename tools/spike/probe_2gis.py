"""Спайк этапа 0: проверка параметров списка 2GIS через fetch из контекста страницы.

Проверяем: contact_groups в списке, максимальный page_size, лимит страниц, задержку, работу headless.
Пишет только агрегаты (без контактов) в stdout.

    uv run python tools/spike/probe_2gis.py [--headless-new | --headed]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from urllib.parse import parse_qsl, urlencode, urlsplit

from playwright.async_api import async_playwright

FETCH_JS = """async (url) => {
  const t = performance.now();
  const r = await fetch(url, {credentials: 'include'});
  const txt = await r.text();
  let j = null; try { j = JSON.parse(txt); } catch (e) {}
  return {status: r.status, ms: Math.round(performance.now() - t), size: txt.length, json: j};
}"""


def summarize(res: dict) -> dict:
    j = res.get("json") or {}
    meta = j.get("meta", {})
    items = (j.get("result") or {}).get("items") or []
    return {
        "status": res["status"],
        "code": meta.get("code"),
        "err": (meta.get("error") or {}).get("message"),
        "ms": res["ms"],
        "kb": res["size"] // 1024,
        "total": (j.get("result") or {}).get("total"),
        "items": len(items),
        "with_phone": sum(
            1
            for i in items
            if any(c.get("type") == "phone" for g in i.get("contact_groups") or [] for c in g["contacts"])
        ),
        "with_site": sum(
            1
            for i in items
            if any(c.get("type") == "website" for g in i.get("contact_groups") or [] for c in g["contacts"])
        ),
        "with_desc": sum(1 for i in items if i.get("description")),
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--headed", action="store_true")
    mode.add_argument("--headless-new", action="store_true", help="полный Chromium в headless")
    args = ap.parse_args()

    captured: list[str] = []
    async with async_playwright() as pw:
        kw: dict = {"headless": not args.headed}
        if args.headless_new:
            kw["channel"] = "chromium"
        browser = await pw.chromium.launch(**kw)
        ctx = await browser.new_context(locale="ru-RU", viewport={"width": 1400, "height": 900})
        page = await ctx.new_page()
        page.on(
            "request",
            lambda r: captured.append(r.url) if "catalog.api.2gis.ru/3.0/items?" in r.url else None,
        )
        start = "https://2gis.ru/moscow/search/%D0%BA%D0%B0%D1%84%D0%B5"
        await page.goto(start, wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)
        print("url after load:", page.url[:120])
        if "captcha" in page.url:
            print("CAPTCHA on load")
            await browser.close()
            return
        nxt = page.locator("a[href*='/page/2']").first
        await nxt.click()
        await page.wait_for_timeout(3000)
        if not captured:
            print("no /3.0/items request captured")
            await browser.close()
            return

        base = urlsplit(captured[0])
        params = dict(parse_qsl(base.query))
        fields = params["fields"]

        def url(**over: str) -> str:
            p = {**params, **over}
            return f"{base.scheme}://{base.netloc}{base.path}?{urlencode(p)}"

        cases = {
            "baseline ps12 p1": url(page="1"),
            "+contact_groups ps12": url(page="1", fields=fields + ",items.contact_groups"),
            "+contact_groups ps50": url(page="1", page_size="50", fields=fields + ",items.contact_groups"),
            "ps50 p5": url(page="5", page_size="50", fields=fields + ",items.contact_groups"),
            "ps50 p10": url(page="10", page_size="50", fields=fields + ",items.contact_groups"),
            "ps50 p21": url(page="21", page_size="50", fields=fields + ",items.contact_groups"),
            "ps12 p50": url(page="50", page_size="12"),
            "ps12 p84": url(page="84", page_size="12"),
            "ps12 p100": url(page="100", page_size="12"),
        }
        for name, u in cases.items():
            res = await page.evaluate(FETCH_JS, u)
            print(f"{name:24s}", json.dumps(summarize(res), ensure_ascii=False))
            await page.wait_for_timeout(1200)

        # burst: 10 запросов подряд без пауз — чувствительность к частоте
        t = time.monotonic()
        codes = []
        for p in range(1, 11):
            res = await page.evaluate(FETCH_JS, url(page=str(p), page_size="12"))
            codes.append(res["status"])
        print("burst x10:", codes, f"{time.monotonic() - t:.1f}s")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
