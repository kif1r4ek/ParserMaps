"""Сборка результата Гибрида: пары + одиночки → строки для таблицы (FR-06)."""

from __future__ import annotations

from dataclasses import dataclass, field

from parser_maps.core.models import Organization
from parser_maps.hybrid.matcher import match_organizations
from parser_maps.hybrid.normalize import domains_set, phones_set


@dataclass
class HybridRow:
    name: str
    in_2gis: bool
    in_yandex: bool
    gis: Organization | None = None
    yandex: Organization | None = None
    score: float | None = None
    diffs: set[str] = field(default_factory=set)  # поля, где источники расходятся

    @property
    def status(self) -> str:
        if self.in_2gis and self.in_yandex:
            return "both"
        return "2gis" if self.in_2gis else "yandex"

    def phones(self, source: str) -> list[str]:
        org = self.gis if source == "2gis" else self.yandex
        return [p.value for p in org.phones] if org else []

    def site(self, source: str) -> str:
        org = self.gis if source == "2gis" else self.yandex
        return org.websites[0].value if org and org.websites else ""

    def address(self, source: str) -> str:
        org = self.gis if source == "2gis" else self.yandex
        return (org.address or "") if org else ""

    def card_url(self, source: str) -> str:
        org = self.gis if source == "2gis" else self.yandex
        return org.card_url if org else ""


def _diffs(gis: Organization, yandex: Organization, country_code: str) -> set[str]:
    d: set[str] = set()
    gp, yp = phones_set(gis, country_code), phones_set(yandex, country_code)
    if gp and yp and not (gp & yp):
        d.add("phone")
    gd, yd = domains_set(gis), domains_set(yandex)
    if gd and yd and not (gd & yd):
        d.add("site")
    # сайт есть только в одном источнике
    if bool(gd) != bool(yd):
        d.add("site_presence")
    return d


def build_hybrid_rows(
    gis_orgs: list[Organization],
    yandex_orgs: list[Organization],
    *,
    country_code: str = "RU",
    threshold: float = 0.80,
    max_distance_m: float = 100.0,
) -> list[HybridRow]:
    pairs, only_gis, only_yandex = match_organizations(
        gis_orgs,
        yandex_orgs,
        country_code=country_code,
        threshold=threshold,
        max_distance_m=max_distance_m,
    )
    rows: list[HybridRow] = []
    for p in pairs:
        rows.append(
            HybridRow(
                name=p.gis.name or p.yandex.name,
                in_2gis=True,
                in_yandex=True,
                gis=p.gis,
                yandex=p.yandex,
                score=p.match.score,
                diffs=_diffs(p.gis, p.yandex, country_code),
            )
        )
    for g in only_gis:
        rows.append(HybridRow(name=g.name, in_2gis=True, in_yandex=False, gis=g))
    for y in only_yandex:
        rows.append(HybridRow(name=y.name, in_2gis=False, in_yandex=True, yandex=y))
    rows.sort(key=lambda r: (r.status != "both", r.name.lower()))
    return rows
