# PyInstaller spec (onedir). Собирается на Windows: packaging\build.bat.
# Включает geo.sqlite и встроенный Chromium (ms-playwright), чтобы приложение работало без установки Playwright.

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from PyInstaller.building.build_main import Analysis
from PyInstaller.building.api import PYZ, EXE, COLLECT
from PyInstaller.building.datastruct import Tree
from PyInstaller.utils.hooks import collect_all

from parser_maps.geo.db import build_search_index

ROOT = Path(SPECPATH).resolve().parent  # корень репозитория
ENTRY = ROOT / "packaging" / "run_app.py"
APP_ICON = ROOT / "packaging" / "app.ico"

datas = [(str(APP_ICON), "packaging")]
datas += [(str(ROOT / "data" / name), "data")
          for name in ("niches.json", "country_areas.json", "twogis_projects.json")]
datas.append((str(ROOT / "src" / "parser_maps" / "ui" / "assets"), "parser_maps/ui/assets"))
binaries = []
hiddenimports = ["parser_maps", "parser_maps.app.main"]

# Playwright: драйвер (node) + python-пакет
pw_datas, pw_binaries, pw_hidden = collect_all("playwright")
datas += pw_datas
binaries += pw_binaries
hiddenimports += pw_hidden

# Справочник географии (build.bat собирает его в data/geo.sqlite до запуска PyInstaller)
geo = ROOT / "data" / "geo.sqlite"
if geo.exists():
    # Согласованный снимок: сборщик OSM может в это время дописывать исходную БД.
    snapshot = ROOT / "build" / "packaged_geo" / "geo.sqlite"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(geo.as_uri() + "?mode=ro", uri=True)) as source_db:
        with closing(sqlite3.connect(snapshot)) as bundled_db:
            source_db.backup(bundled_db)
            build_search_index(bundled_db)
            if bundled_db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise SystemExit("Проверка целостности справочника не прошла — сборка остановлена")
    datas.append((str(snapshot), "data"))
else:
    raise SystemExit("Не найден data/geo.sqlite — сначала запустите build_geo (см. build.bat)")

# Встроенный Chromium: build.bat ставит его в build/ms-playwright через PLAYWRIGHT_BROWSERS_PATH
browsers_dir = os.environ.get("PARSER_MAPS_BROWSERS", str(ROOT / "build" / "ms-playwright"))
browsers_tree = None
if Path(browsers_dir).exists():
    # Нужен только оконный Chromium (+ winldd для проверки зависимостей на Windows).
    # Исключаем headless_shell и ffmpeg — они не используются и весят сотни МБ.
    _skip = ("chromium_headless_shell", "ffmpeg")
    browsers_tree = [e for e in Tree(browsers_dir, prefix="ms-playwright")
                     if not any(s in e[0].replace("\\", "/") for s in _skip)]
else:
    raise SystemExit(f"Не найден Chromium в {browsers_dir} — сначала установите его (см. build.bat)")

a = Analysis(
    [str(ENTRY)],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "mypy", "ruff"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ParserMaps",
    debug=False,
    strip=False,
    upx=False,
    console=False,  # GUI без консоли
    icon=str(APP_ICON),
)

COLLECT(
    exe,
    a.binaries,
    a.datas,
    browsers_tree,
    strip=False,
    upx=False,
    name="ParserMaps",
)
