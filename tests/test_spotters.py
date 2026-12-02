import asyncio
import csv
import io
import json
import unittest
import urllib.error

from app import spotters
from app.config import Filters, Station
from app.core import Catalog, evaluate
from app.service import ASSETS

with (ASSETS / "cty.csv").open(encoding="utf8") as f:
    CATALOG = Catalog(json.loads((ASSETS / "entities.json").read_text()), csv.reader(f))


class DB(dict):
    def put(self, **kw):
        self.update(kw)


def callook(status="VALID", lat="41.714775", lon="-72.727260"):
    return json.dumps({"status": status, "type": "PERSON", "location": {"latitude": lat, "longitude": lon}})


class Lookups(unittest.TestCase):
    def test_grid_and_answer(self):
        self.assertEqual(spotters.to_grid(41.714775, -72.727260), "FN31pr")  # W1AW
        self.assertEqual(spotters.from_callook(callook()), "FN31pr")
        self.assertEqual(spotters.from_callook(callook("INVALID")), "")
        self.assertEqual(spotters.from_callook(callook(lat="0", lon="0")), "")

    def make(self, lookup, clock=lambda: 1_800_000_000):
        return spotters.Locator(DB(), lambda: True, lookup=lookup, clock=clock)

    def test_who_gets_looked_up(self):
        calls = []
        loc = self.make(lambda c: calls.append(c) or "EM35aa")
        for c in ("KZ5J", "W8XYZ/M", "JA1AA", "VE3ABC", "KZ5J"):
            loc.want(c)
        self.assertEqual(loc.pending, ["KZ5J"])  # once; portable and DX skipped
        self.assertEqual(loc.grids()["VE3ABC"][:4], "FN03")  # Ontario, no lookup
        asyncio.run(loc.step())
        self.assertEqual((calls, loc.grids()["KZ5J"]), (["KZ5J"], "EM35aa"))
        loc.want("KZ5J")
        self.assertEqual(loc.pending, [])  # remembered

    def test_backs_off_on_refusal(self):
        def refuse(call):
            raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, io.BytesIO())
        loc = self.make(refuse)
        loc.want("KZ5J")
        asyncio.run(loc.step())
        self.assertEqual(loc.pending, ["KZ5J"])  # kept for later
        self.assertGreater(loc.paused_until, 0)
        asyncio.run(loc.step())  # still paused: no new request
        self.assertIn("Paused", loc.state)

    def test_not_found_is_remembered_and_daily_cap(self):
        loc = self.make(lambda c: spotters.from_callook(callook("INVALID")))
        loc.want("K1ZZZ")
        asyncio.run(loc.step())
        self.assertEqual(loc.known["K1ZZZ"]["grid"], "")  # INVALID: remembered as a miss
        def gone(call):
            raise urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO())
        loc404 = self.make(gone)
        loc404.want("K1YYY")
        asyncio.run(loc404.step())
        self.assertNotIn("K1YYY", loc404.known)  # HTTP 404: retried later, not a miss
        self.assertEqual(loc404.pending, ["K1YYY"])
        loc2 = self.make(lambda c: "EM35aa")
        loc2.today, loc2.day = spotters.DAILY_CAP, "2027-01-15"
        loc2.want("KZ5J")
        asyncio.run(loc2.step())
        self.assertEqual(loc2.pending, ["KZ5J"])
        self.assertIn("limit", loc2.state)


class FiltersUseLocations(unittest.TestCase):
    def test_region_filter_now_applies_to_located_spotters(self):
        now = 1_800_000_000
        spots = [
            dict(id=1, call="A35TV", spotter="KZ5J", source="Cluster", khz=18079.0, mode="CW", snr=None, time=now - 60, grid=""),
            dict(id=2, call="A35TV", spotter="W8ABC", source="Cluster", khz=18080.0, mode="CW", snr=None, time=now - 60, grid=""),
            dict(id=3, call="VK9XX", spotter="K9NEW", source="Cluster", khz=18081.0, mode="CW", snr=None, time=now - 60, grid=""),
        ]
        cfg = {**Station(call="N0CALL", grid="EN72").model_dump(), "nodes": {},
               "spotters": {"KZ5J": "EM34aa", "W8ABC": spotters.to_grid(42.7, -84.5)}}  # Arkansas, Michigan
        f = {**Filters(profile="All spots", modes=["CW"], bands=["17m"]).model_dump(), "regions": ["US-MI", "US-OH"]}
        visible, _, audit = evaluate(spots, cfg, f, None, CATALOG, set(), now)
        rows = {r["spotter"]: r for r in audit}
        self.assertIn("Receiver region outside selection or unknown", rows["KZ5J"]["reasons"])
        self.assertEqual(rows["W8ABC"]["reasons"], [])
        self.assertIn("US-MI", rows["W8ABC"]["location"])
        self.assertEqual(rows["K9NEW"]["reasons"], [])  # not looked up yet: shown, as before


if __name__ == "__main__":
    unittest.main()
