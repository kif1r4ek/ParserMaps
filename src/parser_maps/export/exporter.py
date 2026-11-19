"""Экспорт организаций в XLSX и CSV (FR-10). Google Таблицы — позже (этап 6)."""

from __future__ import annotations

import csv
from collections.abc import Iterable
from pathlib import Path

import xlsxwriter

from parser_maps.core.models import Organization
from parser_maps.export.columns import COLUMN_BY_KEY, DEFAULT_KEYS, row_values


def export_csv(orgs: Iterable[Organization], path: Path, *, keys: list[str] | None = None) -> int:
    keys = keys or DEFAULT_KEYS
    titles = [COLUMN_BY_KEY[k].title for k in keys]
    count = 0
    # utf-8-sig — чтобы Excel на Windows корректно открывал кириллицу
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(titles)
        for org in orgs:
            writer.writerow(row_values(org, keys))
            count += 1
    return count


def export_xlsx(orgs: Iterable[Organization], path: Path, *, keys: list[str] | None = None) -> int:
    keys = keys or DEFAULT_KEYS
    titles = [COLUMN_BY_KEY[k].title for k in keys]
    wb = xlsxwriter.Workbook(str(path), {"constant_memory": True})
    ws = wb.add_worksheet("Организации")
    header_fmt = wb.add_format({"bold": True, "bg_color": "#EEF1F6", "border": 1})
    ws.freeze_panes(1, 0)
    for col, title in enumerate(titles):
        ws.write(0, col, title, header_fmt)
        ws.set_column(col, col, max(12, min(48, len(title) + 6)))
    count = 0
    for r, org in enumerate(orgs, start=1):
        for c, value in enumerate(row_values(org, keys)):
            ws.write_string(r, c, value)
        count += 1
    ws.autofilter(0, 0, count, len(titles) - 1)
    wb.close()
    return count
