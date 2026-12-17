import csv
import json
import unittest
from unittest.mock import patch

from app.core import Catalog, distance
from app.odds import build_index, chance
from app.service import ASSETS

with (ASSETS / "cty.csv").open(encoding="utf8") as f:
    CATALOG = Catalog(json.loads((ASSETS / "entities.json").read_text()), csv.reader(f))

NOW = 1_800_000_000
CFG = dict(
    call="N0CALL",
    grid="EN72",  # Michigan
    receivers={},
    overrides={},
    nodes={
        "K8NEAR": {"grid": "EN82"},  # ~150 km away
        "W6FAR": {"grid": "CM87"},  # California, far from me
        "EA8SKM": {"grid": "IL18"},  # Canary Islands, near EA8
    },
)


def s(call, spotter, source="RBN", khz=14025.0, snr=20, mode="CW", ago=60, grid=""):
    return dict(call=call, spotter=spotter, source=source, khz=khz, snr=snr,
                mode=mode, time=NOW - ago, grid=grid)


def row(call="EA8XYZ", band="20m"):
    return dict(call=call, band=band, dxcc=CATALOG.resolve(call))


class Chance(unittest.TestCase):
    def score(self, spots, r=None):
        return chance(r or row(), build_index(spots, CFG, CATALOG, NOW), CATALOG, NOW)

    def test_reverse_path_reuse_and_expiry(self):
        reports = [s("N0CALL", "EA8SKM", ago=90), s("N0CALL", "EA8SKM", ago=10),
                   s("N0CALL", "SECOND", grid="IL18", ago=30)]
        idx = build_index(reports, CFG, CATALOG, NOW)
        with patch("app.odds.distance", wraps=distance) as measure:
            first = chance(row(), idx, CATALOG, NOW)
            self.assertEqual(first["score"], 23)  # two distinct receivers
            self.assertIn("EA8SKM", first["reasons"][0])
            self.assertEqual(chance(row("EA8ABC"), idx, CATALOG, NOW), first)
            self.assertEqual(measure.call_count, len(reports))
            self.assertIsNone(chance(row(band="40m"), idx, CATALOG, NOW)["score"])
            self.assertIsNone(chance(row("JA1ABC"), idx, CATALOG, NOW)["score"])
            self.assertEqual(measure.call_count, 2 * len(reports))
        self.assertIsNone(self.score([])["score"])

    def test_entity_locations(self):
        lat, lon = CATALOG.where[CATALOG.resolve("EA8XYZ")]
        self.assertAlmostEqual(lat, 28.3, delta=1)
        self.assertLess(lon, -10)  # west is negative

    def test_no_evidence(self):
        c = self.score([s("EA8XYZ", "W6FAR")])
        self.assertIsNone(c["score"])
        self.assertEqual(c["label"], "No data")

    def test_my_own_decode_is_best(self):
        c = self.score([s("EA8XYZ", "N0CALL", source="WSJT-X", mode="FT8", snr=-5)])
        self.assertEqual(c["label"], "Good")
        self.assertIn("You decoded it at -05 dB", c["reasons"][0].replace("-5", "-05"))

    def test_near_skimmer_strength_matters(self):
        weak = self.score([s("EA8XYZ", "K8NEAR", snr=6)])
        strong = self.score([s("EA8XYZ", "K8NEAR", snr=30)])
        self.assertLess(weak["score"], strong["score"])
        self.assertIn("within 800 km", strong["reasons"][0])

    def test_my_signal_heard_near_the_dx(self):
        c = self.score([s("N0CALL", "EA8SKM", snr=12)])
        self.assertEqual(c["label"], "Low")
        self.assertIn("EA8SKM", c["reasons"][0])
        both = self.score([s("N0CALL", "EA8SKM"), s("EA8XYZ", "K8NEAR", snr=25)])
        self.assertEqual(both["label"], "Good")

    def test_same_entity_heard_near_me(self):
        c = self.score([s("EA8ABC", "K8NEAR")])
        self.assertIn("other station", c["reasons"][0])

    def test_other_band_and_old_spots_ignored(self):
        c = self.score([s("EA8XYZ", "K8NEAR", khz=7025.0), s("EA8XYZ", "K8NEAR", ago=3600)])
        self.assertIsNone(c["score"])

    def test_needs_grid(self):
        c = chance(row(), build_index([], {**CFG, "grid": ""}, CATALOG, NOW), CATALOG, NOW)
        self.assertEqual(c["label"], "Set grid")


if __name__ == "__main__":
    unittest.main()
