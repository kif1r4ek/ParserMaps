"""Границы стран из Natural Earth для поиска общенационального масштаба."""

from __future__ import annotations

import json
from functools import cache

from shapely import wkb
from shapely.geometry import shape

from parser_maps.app.resources import resource_dir
from parser_maps.geo.area import Area, load_area


@cache
def country_area(code: str) -> Area:
    file = resource_dir() / "data" / "country_areas.json"
    geometry = json.loads(file.read_text(encoding="utf-8"))[code]
    return load_area(wkb.dumps(shape(geometry)))
