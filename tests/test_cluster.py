import csv
import json
import unittest

from app.config import Filters, Station
from app.core import Catalog, evaluate, source_summary
from app.service import ASSETS

with (ASSETS / "cty.csv").open(encoding="utf8") as f:
    CATALOG = Catalog(json.loads((ASSETS / "entities.json").read_text()), csv.reader(f))
NOW = 1_800_000_000


def spot(i, call, spotter, source, khz=14025.0, mode="CW", grid=""):
    return dict(id=i, call=call, spotter=spotter, source=source, khz=khz, mode=mode,
                snr=20, time=NOW - 60, grid=grid)


def run(spots, **filters):
    cfg = {**Station(call="N0CALL", grid="EN72").model_dump(),
           "nodes": {"K8NEAR": {"grid": "EN82"}, "W3LPL": {"grid": "FM19"}}}
    f = {**Filters(profile="All spots", modes=["CW", "SSB"], bands=["20m"]).model_dump(), **filters}
    return evaluate(spots, cfg, f, None, CATALOG, set(), NOW), f


class Guantanamo(unittest.TestCase):
    def test_kg4_suffix_rule(self):
        gtmo, usa = 105, CATALOG.resolve("K1ABC")
        self.assertEqual(CATALOG.resolve("KG4AB"), gtmo)  # 2-letter suffix
        self.assertEqual(CATALOG.resolve("KG4ABC"), usa)  # ordinary US call
        self.assertEqual(CATALOG.resolve("KG4R"), usa)  # US Extra-class 2x1
        self.assertEqual(CATALOG.resolve("KG4AC"), gtmo)  # listed exactly


class ClusterSpots(unittest.TestCase):
    def test_people_spots_pass_skimmer_filters(self):
        spots = [spot(1, "JA1AA", "W8XYZ", "Cluster", 14200.0, "SSB"),
                 spot(2, "VK2AA", "K8NEAR", "RBN")]
        # Picked skimmers only (the wizard's "only the skimmers you tick").
        (visible, _, audit), _ = run(spots, allow=["K8NEAR"])
        self.assertEqual({r["call"] for r in visible}, {"JA1AA", "VK2AA"})
        (visible, _, _), _ = run(spots, radius=500)
        self.assertIn("JA1AA", {r["call"] for r in visible})
        # Unticking the setting holds them to the filters again.
        (visible, _, _), _ = run(spots, allow=["K8NEAR"], cluster_any=False)
        self.assertEqual({r["call"] for r in visible}, {"VK2AA"})

    def test_relayed_skimmer_spots_are_placed(self):
        # A cluster relaying W3LPL's skimmer: located, so the radius applies.
        (visible, _, audit), _ = run([spot(1, "JA1AA", "W3LPL", "Cluster")], radius=500)
        self.assertEqual(visible, [])
        self.assertIn("Outside receiver radius", audit[0]["reasons"][0])

    def test_one_row_lists_every_source(self):
        spots = [spot(1, "JA1AA", "K8NEAR", "RBN"), spot(2, "JA1AA", "W8XYZ", "Cluster")]
        (visible, _, audit), f = run(spots)
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0]["sources"], ["Cluster", "RBN"])
        summary = source_summary(audit, f)
        self.assertEqual(summary["Cluster"]["received"], 1)
        self.assertEqual(summary["Cluster"]["shown"] + summary["Cluster"]["also"], 1)

    def test_summary_says_why_hidden(self):
        spots = [spot(1, "JA1AA", "W8XYZ", "Cluster", 7025.0)]  # 40 m is off
        (_, _, audit), f = run(spots)
        self.assertEqual(source_summary(audit, f)["Cluster"]["hidden"], {"Band disabled": 1})


if __name__ == "__main__":
    unittest.main()


class OwnDecodes(unittest.TestCase):
    """Your own WSJT-X decodes were heard by you: the "where it was heard"
    filters never hide them."""

    def test_wsjtx_passes_every_receiver_filter(self):
        s = spot(1, "XU7AKS", "N0CALL", "WSJT-X", 28075.0, "FT8", grid="EN72WI")
        (visible, _, audit), _ = run(
            [s], bands=["10m"], modes=["FT8"], zones=["4"], regions=["US-OH"],
            radius=1, allow=["K8NEAR"], continents=["EU"],
        )
        self.assertEqual(audit[0]["reasons"], [])
        self.assertEqual([r["call"] for r in visible], ["XU7AKS"])

    def test_receivers_in_builtin_regions_have_cq_zone_4(self):
        # An RBN skimmer placed only by its grid in Michigan.
        s = spot(1, "XU7AKS", "K8NEAR", "RBN")
        (visible, _, audit), _ = run([s], zones=["4"])
        self.assertEqual(audit[0]["reasons"], [])
        (visible, _, audit), _ = run([s], zones=["5"])
        self.assertIn("Receiver zone outside selection or unknown", audit[0]["reasons"])
