"""Разрешение путей к ресурсам (geo.sqlite, Chromium) для исходников и собранного .exe.

PyInstaller (onedir) кладёт данные рядом с исполняемым файлом (sys._MEIPASS). В сборке Chromium
лежит в <ресурсы>/ms-playwright, и мы указываем на него через PLAYWRIGHT_BROWSERS_PATH.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return getattr(sys, "frozen", False)


def resource_dir() -> Path:
    """Папка с бандл-ресурсами (data/, ms-playwright/) в сборке; корень репозитория в исходниках."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    # из исходников: src/parser_maps/app/resources.py → корень репозитория
    return Path(__file__).resolve().parents[3]


def geo_db_path(fallback: Path | None = None) -> Path:
    """Путь к geo.sqlite: бандл-ресурс в сборке, data/geo.sqlite в исходниках, иначе fallback."""
    bundled = resource_dir() / "data" / "geo.sqlite"
    if bundled.exists():
        return bundled
    if fallback is not None:
        return fallback
    return bundled


def setup_playwright_env() -> None:
    """В собранном приложении указать Playwright на встроенный Chromium."""
    if not is_frozen():
        return
    browsers = resource_dir() / "ms-playwright"
    if browsers.exists():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers)
