"""Экспорт результата Гибрида в XLSX и CSV."""

from __future__ import annotations

import csv
from collections.abc import Iterable
from pathlib import Path

import xlsxwriter

from parser_maps.hybrid.runner import HybridRow

_HEADERS = [
    "Название", "В 2ГИС", "В Яндексе", "Совпадение",
    "Телефоны 2ГИС", "Телефоны Яндекс", "Сайт 2ГИС", "Сайт Яндекс",
    "Адрес 2ГИС", "Адрес Яндекс", "Карточка 2ГИС", "Карточка Яндекс", "Расхождения",
]


def _row(r: HybridRow) -> list[str]:
    return [
        r.name,
        "да" if r.in_2gis else "нет",
        "да" if r.in_yandex else "нет",
        f"{r.score:.0%}" if r.score is not None else "",
        ", ".join(r.phones("2gis")),
        ", ".join(r.phones("yandex")),
        r.site("2gis"),
        r.site("yandex"),
        r.address("2gis"),
        r.address("yandex"),
        r.card_url("2gis"),
        r.card_url("yandex"),
        ", ".join(sorted(r.diffs)),
    ]


def export_hybrid_csv(rows: Iterable[HybridRow], path: Path) -> int:
    count = 0
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(_HEADERS)
        for r in rows:
            writer.writerow(_row(r))
            count += 1
    return count


def export_hybrid_xlsx(rows: Iterable[HybridRow], path: Path) -> int:
    wb = xlsxwriter.Workbook(str(path), {"constant_memory": True})
    ws = wb.add_worksheet("Гибрид")
    header_fmt = wb.add_format({"bold": True, "bg_color": "#EEF1F6", "border": 1})
    ws.freeze_panes(1, 0)
    for c, title in enumerate(_HEADERS):
        ws.write(0, c, title, header_fmt)
        ws.set_column(c, c, max(12, min(48, len(title) + 6)))
    count = 0
    for i, r in enumerate(rows, start=1):
        for c, value in enumerate(_row(r)):
            ws.write_string(i, c, value)
        count += 1
    ws.autofilter(0, 0, count, len(_HEADERS) - 1)
    wb.close()
    return count
