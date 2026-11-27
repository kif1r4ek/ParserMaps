"""Сборка справочника географии data/geo.sqlite из дампов GeoNames (CC-BY).

Скачивает дампы RU, KZ, BY, оставляет населённые пункты (класс P) и регионы (ADM1),
подбирает русское название из alternatenames. Запуск (Windows Python):

    uv run python tools/build_geo.py

Атрибуция GeoNames (CC-BY 4.0) указывается в README/О программе.
"""

from __future__ import annotations

import io
import re
import sqlite3
import sys
import urllib.request
import zipfile
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from sqlalchemy.orm import Session  # noqa: E402

from parser_maps.geo.db import build_search_index, make_geo_engine  # noqa: E402
from parser_maps.geo.schema import Country, GeoBase, Locality, Region  # noqa: E402

COUNTRIES = {"RU": "Россия", "KZ": "Казахстан", "BY": "Беларусь"}
_HAS_CYRILLIC = re.compile(r"[Ѐ-ӿ]")

# feature code -> тип для UI
_CITY_CODES = {"PPLC", "PPLA", "PPLA2"}


def _download_raw(path: str, member: str) -> bytes:
    url = f"https://download.geonames.org/export/dump/{path}"
    print(f"  скачиваю {url}")
    with urllib.request.urlopen(url, timeout=240) as resp:  # noqa: S310 (доверенный источник)
        data = resp.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(member)


def _russian_name_map(cc: str) -> dict[int, str]:
    """geonameid -> лучшее русское название из alternateNames (isolanguage=ru).

    Приоритет: isPreferredName=1; исторические названия (isHistoric=1) пропускаем.
    """
    raw = _download_raw(f"alternatenames/{cc}.zip", f"{cc}.txt")
    best: dict[int, str] = {}
    preferred: set[int] = set()
    for line in raw.decode("utf-8").splitlines():
        f = line.split("\t")
        if len(f) < 4 or f[2] != "ru":
            continue
        is_preferred = len(f) > 4 and f[4] == "1"
        is_historic = len(f) > 7 and f[7] == "1"
        if is_historic:
            continue
        geoid = int(f[1])
        if geoid in preferred:
            continue
        if is_preferred:
            best[geoid] = f[3]
            preferred.add(geoid)
        else:
            best.setdefault(geoid, f[3])
    return best


def _russian_name(geoid: int, name: str, ru_map: dict[int, str]) -> str:
    """Русское название: из карты alternateNames, иначе name (если кириллица)."""
    if geoid in ru_map:
        return ru_map[geoid]
    return name


def _locality_type(feature_code: str, population: int) -> str:
    if feature_code in _CITY_CODES or population >= 10000:
        return "city"
    if population >= 1000:
        return "town"
    return "village"


def _parse_country(cc: str, raw: bytes, ru_map: dict[int, str], session: Session) -> tuple[int, int]:
    regions = 0
    localities = 0
    for line in raw.decode("utf-8").splitlines():
        f = line.split("\t")
        if len(f) < 15:
            continue
        geoid = int(f[0])
        name, ascii_name = f[1], f[2]
        lat, lon = float(f[4]), float(f[5])
        fclass, fcode = f[6], f[7]
        admin1 = f[10]
        population = int(f[14]) if f[14].isdigit() else 0
        ru_name = _russian_name(geoid, name, ru_map)

        if fcode == "ADM1":
            session.merge(
                Region(id=geoid, country_code=cc, admin1_code=admin1, name=ru_name)
            )
            regions += 1
        elif fclass == "P":
            session.add(
                Locality(
                    id=geoid,
                    country_code=cc,
                    admin1_code=admin1,
                    name=ru_name,
                    name_ascii=ascii_name,
                    type=_locality_type(fcode, population),
                    feature_code=fcode,
                    population=population,
                    lat=lat,
                    lon=lon,
                )
            )
            localities += 1
    return regions, localities


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "data" / "geo.sqlite"
    if out.exists():
        out.unlink()
    engine = make_geo_engine(out)
    GeoBase.metadata.create_all(engine)
    total_r = total_l = 0
    with Session(engine) as s:
        for cc, cname in COUNTRIES.items():
            print(f"{cc} ({cname})")
            s.add(Country(code=cc, name=cname))
            ru_map = _russian_name_map(cc)
            raw = _download_raw(f"{cc}.zip", f"{cc}.txt")
            r, loc = _parse_country(cc, raw, ru_map, s)
            total_r += r
            total_l += loc
            s.commit()
            print(f"  регионов: {r}, населённых пунктов: {loc}")
    with closing(sqlite3.connect(out)) as db:
        build_search_index(db)
    size_mb = out.stat().st_size / 1024 / 1024
    print(f"\nГотово: {out}  ({size_mb:.1f} МБ), регионов {total_r}, пунктов {total_l}")


if __name__ == "__main__":
    main()
