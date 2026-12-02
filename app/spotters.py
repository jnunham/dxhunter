"""Where DX cluster spotters are.

Most cluster spots come from people, and the spot line doesn't say where
they are. Without a location, your "near me" filters (region, distance) can't
judge them. This finds one:

- US callsigns: looked up once each on callook.info (free, public FCC
  licence data, no key). The answer is the licensee's address, which is
  where nearly all of them operate from. Remembered for 30 days ("not found"
  for 7), so after the first day only new spotters are looked up.
- Canadian callsigns: the province comes from the prefix (VE3 = Ontario),
  no lookup.
- Portable / mobile calls (anything with "/") stay unknown.

Gentle on the free service: one lookup per second at most, a daily cap,
only spotters of spots that already pass your band / mode / "needed"
filters, a clear User-Agent, and an hour's pause if it refuses or fails.
"""

import asyncio
import json
import re
import time
import urllib.error
import urllib.request

LOOKUP = "https://callook.info/{}/json"
AGENT = "DX Hunter (+https://github.com/jnunham/dxhunter)"
KEEP = 30 * 86400  # a found location
KEEP_MISS = 7 * 86400  # "no such US licence"
DAILY_CAP = 300
PAUSE = 3600  # after a refusal or failure

US = re.compile(r"(?:[KNW][A-Z]?|A[A-L])\d[A-Z]{1,3}")
# Canadian prefix -> a point inside that province (lat, lon), close enough
# for region filters. Territories are left unknown.
CANADA = {
    "VE1": (44.65, -63.57),  # Nova Scotia (Halifax)
    "VA1": (44.65, -63.57),
    "VE2": (45.50, -73.57),  # Quebec (Montreal)
    "VA2": (45.50, -73.57),
    "VE3": (43.65, -79.38),  # Ontario (Toronto)
    "VA3": (43.65, -79.38),
    "VE4": (49.90, -97.14),  # Manitoba (Winnipeg)
    "VA4": (49.90, -97.14),
    "VE5": (50.45, -104.61),  # Saskatchewan (Regina)
    "VA5": (50.45, -104.61),
    "VE6": (51.05, -114.07),  # Alberta (Calgary)
    "VA6": (51.05, -114.07),
    "VE7": (49.28, -123.12),  # British Columbia (Vancouver)
    "VA7": (49.28, -123.12),
    "VE9": (45.96, -66.64),  # New Brunswick (Fredericton)
    "VY2": (46.24, -63.13),  # Prince Edward Island
    "VO1": (47.56, -52.71),  # Newfoundland
    "VO2": (53.30, -60.42),  # Labrador
}
CANADA_CALL = re.compile(r"(V[AEOY]\d)[A-Z]{1,4}")


def to_grid(lat, lon):
    """6-character Maidenhead locator."""
    lon, lat = lon + 180, lat + 90
    a = chr(65 + int(lon // 20)) + chr(65 + int(lat // 10))
    b = str(int(lon % 20 // 2)) + str(int(lat % 10))
    c = chr(97 + int(lon % 2 * 12)) + chr(97 + int(lat % 1 * 24))
    return a + b + c


def from_callook(body):
    """Grid from a callook.info JSON answer; "" for no valid licence."""
    data = json.loads(body)
    if data.get("status") != "VALID":
        return ""
    loc = data.get("location") or {}
    try:
        lat, lon = float(loc["latitude"]), float(loc["longitude"])
    except (KeyError, TypeError, ValueError):
        return ""
    if not (-90 < lat < 90 and -180 < lon < 180) or (lat == 0 and lon == 0):
        return ""
    return to_grid(lat, lon)


def fetch(call):
    req = urllib.request.Request(LOOKUP.format(call), headers={"User-Agent": AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return from_callook(r.read(200_000))


class Locator:
    def __init__(self, db, enabled, lookup=fetch, clock=time.time):
        self.db, self.enabled, self.lookup, self.clock = db, enabled, lookup, clock
        self.known = db.get("spotter_locations", {})  # call -> {"grid": str, "t": time}
        self.pending = []
        self.paused_until = 0
        self.day, self.today = "", 0
        self.state = "Idle"

    def grids(self):
        """call -> grid for every spotter located so far (for the filters)."""
        out = {c: v["grid"] for c, v in self.known.items() if v["grid"]}
        return out

    def want(self, call):
        """Ask for a spotter's location (cheap; does nothing if known)."""
        if "/" in call or not self.enabled():
            return
        m = CANADA_CALL.fullmatch(call)
        if m and m[1] in CANADA and call not in self.known:
            self.known[call] = dict(grid=to_grid(*CANADA[m[1]]), t=self.clock())
            return
        if not US.fullmatch(call):
            return
        entry = self.known.get(call)
        if entry and self.clock() - entry["t"] < (KEEP if entry["grid"] else KEEP_MISS):
            return
        if call not in self.pending and len(self.pending) < 2000:
            self.pending.append(call)

    def summary(self):
        return dict(
            located=sum(1 for v in self.known.values() if v["grid"]),
            pending=len(self.pending),
            state=self.state,
        )

    async def run(self):
        while True:
            await asyncio.sleep(1)  # at most one lookup per second
            await self.step()

    async def step(self):
        """One lookup, if one is due."""
        if not self.pending or not self.enabled():
            self.state = "Idle" if self.enabled() else "Off"
            return
        now = self.clock()
        if now < self.paused_until:
            self.state = "Paused after an error · retrying " + time.strftime("%H:%M UTC", time.gmtime(self.paused_until))
            return
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if day != self.day:
            self.day, self.today = day, 0
        if self.today >= DAILY_CAP:
            self.state = "Daily lookup limit reached · continues tomorrow"
            return
        call = self.pending.pop(0)
        self.today += 1
        try:
            grid = await asyncio.to_thread(self.lookup, call)
        except urllib.error.HTTPError as exc:
            # Callook answers an unknown callsign with status INVALID, not an
            # HTTP error, so any HTTP error (even 404) means "try later":
            # never record it as "no such licence".
            self.pending.insert(0, call)
            self.paused_until = now + PAUSE
            self.state = "Paused: HTTP " + str(exc.code)
            return
        except (urllib.error.URLError, OSError, ValueError) as exc:
            # Refused (429), server trouble or no network: back off.
            self.pending.insert(0, call)
            self.paused_until = now + PAUSE
            self.state = "Paused: " + str(getattr(exc, "code", None) or type(exc).__name__)
            return
        self.known[call] = dict(grid=grid, t=now)
        self.db.put(spotter_locations=self.known)
        self.state = "Looking up spotters" if self.pending else "Idle"
