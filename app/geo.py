"""Classify the receiver grid centre against Natural Earth admin-1 polygons."""

import json
from functools import lru_cache
from pathlib import Path


def contains(ring, x, y):
    inside = False
    a, b = ring[-1]
    for c, d in ring:
        if (b > y) != (d > y) and x < (c - a) * (y - b) / (d - b) + a:
            inside = not inside
        a, b = c, d
    return inside


def load():
    polygons = []
    for code, g in json.loads(
        Path(__file__).with_name("regions.json").read_text()
    ).items():
        for rings in (
            g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        ):
            xs, ys = zip(*rings[0])
            polygons.append((min(xs), max(xs), min(ys), max(ys), code, rings))
    return polygons


POLYGONS = load()


@lru_cache(maxsize=4096)
def region(point):
    if point:
        y, x = point
        for west, east, south, north, code, rings in POLYGONS:
            if west <= x <= east and south <= y <= north and contains(rings[0], x, y):
                if not any(contains(hole, x, y) for hole in rings[1:]):
                    return dict(
                        region=code,
                        country=code[:2],
                        continent="NA",
                        zone=CQ_ZONE.get(code, ""),
                    )
    return {}


# CQ zone of each built-in region (all of them are zone 4).
CQ_ZONE = {
    "US-MI": "4",
    "US-OH": "4",
    "US-IN": "4",
    "US-IL": "4",
    "US-WI": "4",
    "CA-ON": "4",
}

NAMES = {
    "US-MI": "Michigan",
    "US-OH": "Ohio",
    "US-IN": "Indiana",
    "US-IL": "Illinois",
    "US-WI": "Wisconsin",
    "CA-ON": "Ontario",
}


def available():
    """Region codes with built-in polygons, for the filter chips."""
    codes = sorted({p[4] for p in POLYGONS})
    return {c: NAMES.get(c, c) for c in codes}
