"""Pure award and receiver filtering, shared by the table and inspection API."""

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import dxpeditions, modes
from .geo import region

BANDS = {
    "160m": (1800, 2000),
    "80m": (3500, 4000),
    "60m": (5250, 5450),
    "40m": (7000, 7300),
    "30m": (10100, 10150),
    "20m": (14000, 14350),
    "17m": (18068, 18168),
    "15m": (21000, 21450),
    "12m": (24890, 24990),
    "10m": (28000, 29700),
    "6m": (50000, 54000),
    "2m": (144000, 148000),
}
DIGITAL = set(json.loads(Path(__file__).with_name("digital_modes.json").read_text()))
PROFILES = [
    "ATNO",
    "All-time unconfirmed",
    "Digital DXCC needed",
    "Band-specific DXCC needed",
    "All spots",
]
SOURCES = ["RBN", "Cluster", "WSJT-X"]
DEFAULT = dict(
    profile="ATNO",
    bands=list(BANDS)[3:-1],
    modes=["FT8", "FT4"],
    sources=SOURCES,
    age=600,
    snr=None,
    lotw=False,
    regions=[],
    countries=[],
    continents=[],
    zones=[],
    radius=None,
    allow=[],
    block=[],
)
GRID = re.compile(r"[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?", re.I)
CALL = re.compile(r"(?=[A-Z0-9/]*[A-Z])(?=[A-Z0-9/]*\d)[A-Z0-9/]{3,18}")


@lru_cache(maxsize=4096)
def center(grid):
    if not GRID.fullmatch(grid or ""):
        return None
    g = grid.upper()
    lon = -180 + 20 * (ord(g[0]) - 65) + 2 * int(g[2])
    lat = -90 + 10 * (ord(g[1]) - 65) + int(g[3])
    dx, dy = 2, 1
    if len(g) >= 6:
        dx, dy = dx / 24, dy / 24
        lon += dx * (ord(g[4]) - 65)
        lat += dy * (ord(g[5]) - 65)
    if len(g) == 8:
        dx, dy = dx / 10, dy / 10
        lon += dx * int(g[6])
        lat += dy * int(g[7])
    return lat + dy / 2, lon + dx / 2


@lru_cache(maxsize=4096)
def distance(a, b):
    lat, lon = map(math.radians, a)
    y, x = map(math.radians, b)
    h = (
        math.sin((y - lat) / 2) ** 2
        + math.cos(lat) * math.cos(y) * math.sin((x - lon) / 2) ** 2
    )
    return round(12742 * math.asin(math.sqrt(min(1, h))), 1)


class Catalog:
    def __init__(self, rows, prefixes=()):
        self.names = {int(r["entityCode"]): r["name"] for r in rows if not r["deleted"]}
        self.exact, self.prefix = {}, {}
        iso = {r["entityCode"]: r.get("countryCode", "") for r in rows}
        self.country_by_primary_prefix = {}
        # Entity centre (lat, lon east-positive); cty.csv gives longitude west-positive.
        self.where = {}
        for row in prefixes:
            code = int(row[2])
            if code not in self.names:
                continue
            if code not in self.where:
                try:
                    self.where[code] = (float(row[6]), -float(row[7]))
                except (IndexError, ValueError):
                    pass
            if iso[code] and iso[code] != "ZZ":
                self.country_by_primary_prefix[row[0].lstrip("*").upper()] = iso[code]
            for token in row[9].rstrip(";").split():
                key = re.split(r"[({<~\[]", token, 1)[0].upper()
                table = self.exact if key.startswith("=") else self.prefix
                table[key.lstrip("=")] = code

    @lru_cache(maxsize=16384)
    def resolve(self, call):
        if call in self.exact:
            return self.exact[call]
        if "/" in call:
            return self.resolve_portable(call)
        # KG4 is Guantanamo Bay only with a two-letter suffix (KG4AB). KG4
        # with one letter (KG4R, a US Extra-class call) or three (KG4ABC) is
        # an ordinary US callsign; Big CTY leaves that rule to the program.
        if re.fullmatch(r"KG4(?:[A-Z]|[A-Z]{3})", call):
            return self.prefix.get("K")
        return next(
            (
                self.prefix[call[:n]]
                for n in range(len(call), 0, -1)
                if call[:n] in self.prefix
            ),
            None,
        )


    # Suffixes that don't change the country: portable, mobile, QRP, a call
    # area digit (W8ABC/4), lighthouse, etc.
    PLAIN_SUFFIX = re.compile(r"P|M|QRP|QRPP|A|B|J|LH|R|T|\d")

    def resolve_portable(self, call):
        """Calls with a "/": the country prefix decides (6Y/W8ABC is Jamaica,
        KH1/KH7Z is Baker & Howland); plain suffixes (/P, /QRP, /4) keep the
        home country; /MM and /AM (at sea, in the air) count for no country."""
        parts = [p for p in call.split("/") if p]
        if any(p in {"MM", "AM"} for p in parts[1:]):
            return None
        parts = [p for i, p in enumerate(parts) if i == 0 or not self.PLAIN_SUFFIX.fullmatch(p)]
        if len(parts) == 1:
            return self.resolve(parts[0])
        if len(parts) != 2:
            return None
        a, b = parts
        # The prefix part is the one that is itself a known prefix (VP2V in
        # W1AW/VP2V), else the shorter one (KH1/KH7Z, 9L/G4ABC); on a tie,
        # the part after the slash (DL1ABC/OE: operating from Austria).
        known = [p for p in (a, b) if p in self.prefix or p in self.exact]
        if len(known) == 1:
            pre = known[0]
        else:
            pre = a if len(a) < len(b) else b
        if pre in self.exact:
            return self.exact[pre]
        return next(
            (self.prefix[pre[:n]] for n in range(len(pre), 0, -1) if pre[:n] in self.prefix),
            None,
        )


def award_reason(profile, entity, band, mode, awards):
    if profile == "All spots":
        return ""
    if awards is None:
        return "Awaiting complete logbook"
    if not entity:
        return "DXCC unresolved"
    entry = awards.get(str(entity))
    if profile == "ATNO" and entry:
        return "Entity worked on some band or mode"
    if profile == "All-time unconfirmed" and entry and entry["confirmed"]:
        return "Entity confirmed on some band or mode"
    if profile == "Digital DXCC needed":
        if mode not in DIGITAL and mode not in modes.DIGITAL:
            return "Spot is not digital"
        if entry and entry["digital"]:
            return "Digital DXCC confirmed"
    if profile == "Band-specific DXCC needed" and entry and band in entry["bands"]:
        return "DXCC confirmed on this band"
    return ""


def band_of(khz):
    return next((b for b, (lo, hi) in BANDS.items() if lo <= khz <= hi), "Unknown")


def receiver_grid(spot, config):
    """Where the receiving station is: its own reported grid, a verified
    receiver from Station settings, or the RBN node list (clusters relay
    skimmer spots too)."""
    rx = config["receivers"].get(spot["spotter"], {})
    if not rx and spot["source"] in ("RBN", "Cluster"):
        rx = config.get("nodes", {}).get(spot["spotter"], {})
    if not rx and spot["source"] == "Cluster":
        rx = {"grid": config.get("spotters", {}).get(spot["spotter"], "")}
    return spot.get("grid") or rx.get("grid", "")


def classify(spot, config, filters, awards, catalog, lotw, home):
    """Enrich and filter one report. Age and duplicate status change on each read."""
    s = spot.copy()
    rx = config["receivers"].get(s["spotter"], {})
    if not rx and s["source"] in ("RBN", "Cluster"):
        # A cluster relays RBN skimmer spots too: place those skimmers.
        rx = config.get("nodes", {}).get(s["spotter"], {})
    if not rx and s["source"] == "Cluster" and config.get("spotters", {}).get(s["spotter"]):
        # A person spotting on the cluster, located from their callsign.
        rx = {"grid": config["spotters"][s["spotter"]]}
    grid = s.get("grid") or rx.get("grid", "")
    point = center(grid)
    # A mobile receiver's old region must not follow it to a different grid.
    if s.get("grid") and rx.get("grid", "").upper() != grid.upper():
        rx = {}
    rx = {**region(point), **{k: v for k, v in rx.items() if v}}
    km = distance(home, point) if home and point else None
    entity = config["overrides"].get(s["call"]) or catalog.resolve(s["call"])
    band = band_of(s["khz"])
    reasons = []
    # Receiver geography and the spotter allowlist are about skimmers.
    # Most DX cluster spots come from people whose location isn't known;
    # by default they aren't held to those filters (or none would show).
    person = s["source"] == "Cluster" and not point
    # "Where it was heard" filters judge other receivers. Your own
    # WSJT-X decodes were heard by you, at home: always near you.
    geo = s["source"] != "WSJT-X" and not (person and filters.get("cluster_any", True))
    if s["source"] not in filters["sources"]:
        reasons.append("Source disabled")
    if band not in filters["bands"]:
        reasons.append("Band disabled")
    # A station from the DX bulletin's list (see dxpeditions.py).
    dxped = dxpeditions.lookup(config.get("dxpeditions"), s["call"])
    # DXpeditions often work off the usual frequencies, where the mode
    # can only be guessed: don't hide them on a guess.
    guessed = s.get("mode_est") or s["mode"] == "Unknown"
    if s["mode"] not in filters["modes"] and not (dxped and guessed):
        reasons.append("Mode disabled")
    if filters["snr"] is not None and (
        s["snr"] is None or s["snr"] < filters["snr"]
    ):
        reasons.append("SNR below threshold or missing")
    if filters["lotw"] and s["call"] not in lotw:
        reasons.append("LoTW activity unverified")
    if s["spotter"] in filters["block"]:
        reasons.append("Spotter blocked")
    if geo and filters["allow"] and s["spotter"] not in filters["allow"]:
        reasons.append("Outside spotter allowlist")
    for key, field in [
        ("regions", "region"),
        ("countries", "country"),
        ("continents", "continent"),
        ("zones", "zone"),
    ]:
        if geo and filters[key] and (not point or rx.get(field) not in filters[key]):
            reasons.append("Receiver " + field + " outside selection or unknown")
    if geo and filters["radius"] is not None and (km is None or km > filters["radius"]):
        reasons.append("Outside receiver radius or distance unknown")
    award = award_reason(filters["profile"], entity, band, s["mode"], awards)
    if award:
        reasons.append(award)
    s.update(
        entity=catalog.names.get(entity, "Unresolved"),
        dxcc=entity,
        band=band,
        location=" · ".join(filter(None, [grid, rx.get("region")])) or "Unknown",
        distance=km,
        reasons=tuple(reasons),
        dxped=dxped,
    )
    return s, bool(point)


def evaluate(spots, config, filters, awards, catalog, lotw, now, prepared=None):
    counts, winners, audit = Counter(), {}, []
    home = center(config["grid"])
    for spot in spots:
        item = prepared.get(spot["id"]) if prepared is not None else None
        if item is None:
            item = classify(spot, config, filters, awards, catalog, lotw, home)
            if prepared is not None:
                prepared[spot["id"]] = item
        template, located = item
        if not located:
            counts["Unknown receiver location"] += 1
        s = template.copy()
        band = s["band"]
        s["age"] = max(0, int(now - s["time"]))
        reasons = s["reasons"] = list(s["reasons"])
        if s["age"] > filters["age"]:
            reasons.insert(0, "Spot expired")
        audit.append(s)
        if reasons:
            continue
        key = (s["call"], band, s["mode"])
        prior = winners.get(key)
        rank = lambda row: (row["source"] == "WSJT-X", row["time"], row["id"])
        if prior and rank(prior) >= rank(s):
            reasons.append("Duplicate of #" + str(prior["id"]))
            # One row per station, but it lists every source that heard it.
            prior["sources"] = sorted({*prior["sources"], s["source"]})
        else:
            s["sources"] = [s["source"]]
            if prior:
                prior["reasons"].append("Duplicate of #" + str(s["id"]))
                s["sources"] = sorted({*prior["sources"], s["source"]})
            winners[key] = s
    for row in audit:
        counts.update(
            "Duplicate" if r.startswith("Duplicate") else r for r in row["reasons"]
        )
    visible = sorted(
        winners.values(),
        key=lambda s: (bool(s.get("dxped")), s["source"] == "WSJT-X", s["time"]),
        reverse=True,
    )
    return visible, counts, audit


def source_summary(audit, filters):
    """Per source: how many recent spots arrived, how many show, how many
    are the same station already shown in another row, and why the rest are
    hidden, so nothing from a source is silently lost."""
    out = {}
    for row in audit:
        if row["age"] > filters["age"]:
            continue
        b = out.setdefault(row["source"], dict(received=0, shown=0, also=0, hidden=Counter()))
        b["received"] += 1
        if not row["reasons"]:
            b["shown"] += 1
        elif all(r.startswith("Duplicate") for r in row["reasons"]):
            b["also"] += 1
        else:
            b["hidden"][row["reasons"][0]] += 1
    return {k: dict(v, hidden=dict(v["hidden"].most_common(4))) for k, v in out.items()}
