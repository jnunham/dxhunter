import csv
import datetime as dt
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app import dxpeditions, modes
from app.config import Filters, Station
from app.core import Catalog, evaluate
from app.service import ASSETS

with (ASSETS / "cty.csv").open(encoding="utf8") as f:
    CATALOG = Catalog(json.loads((ASSETS / "entities.json").read_text()), csv.reader(f))
NOW = 1_800_000_000
TODAY = dt.date(2026, 12, 10)
LIST = {"bulletin": "ARLD049", "stations": [
    {"call": "6Y/W8ABC", "dxcc": "Jamaica", "start": "2026-12-05", "end": "2026-12-20", "kind": "new"},
    {"call": "9L1YXX", "dxcc": "Sierra Leone", "start": None, "end": None, "kind": "need_qsl"},
    {"call": "3D2USU", "dxcc": "Fiji", "start": "2026-11-01", "end": "2026-11-10", "kind": "new"},
    {"call": "KH1/KH7Z", "dxcc": "Baker", "start": "2026-12-15", "end": "2027-01-05", "kind": "new"},
]}


class ListTests(unittest.TestCase):
    def test_only_stations_on_the_air(self):
        table = dxpeditions.active(LIST, TODAY)
        self.assertEqual(sorted(table), ["6Y/W8ABC", "9L1YXX"])  # Fiji ended, Baker not started
        self.assertIn("KH1/KH7Z", dxpeditions.active(LIST, dt.date(2026, 12, 14)))  # a day early is fine

    def test_lookup_ignores_plain_suffixes(self):
        table = dxpeditions.active(LIST, TODAY)
        self.assertEqual(dxpeditions.lookup(table, "6y/w8abc/p")["dxcc"], "Jamaica")
        self.assertEqual(dxpeditions.lookup(table, "9L1YXX/QRP")["kind"], "need_qsl")
        self.assertIsNone(dxpeditions.lookup(table, "W8ABC"))
        self.assertIsNone(dxpeditions.lookup({}, "9L1YXX"))

    def test_url_must_be_http(self):
        for bad in ["", "ftp://x/api", "192.168.1.10:8080/api/dxpeditions", "javascript:alert(1)"]:
            with self.assertRaises(ValueError):
                dxpeditions.check_url(bad)


class FetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/junk":
                    body, code = b"<html>hi</html>", 200
                elif self.headers.get("Authorization") != "Bearer good":
                    body, code = b'{"error": "no"}', 401
                else:
                    body, code = json.dumps(LIST).encode(), 200
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_reads_the_list(self):
        self.assertEqual(dxpeditions.fetch(self.base + "/api/dxpeditions", "good")["bulletin"], "ARLD049")

    def test_plain_reasons(self):
        with self.assertRaisesRegex(RuntimeError, "refused the key"):
            dxpeditions.fetch(self.base + "/api/dxpeditions", "bad")
        with self.assertRaisesRegex(RuntimeError, "didn't return a DXpedition list"):
            dxpeditions.fetch(self.base + "/junk", "good")
        with self.assertRaisesRegex(RuntimeError, "Couldn't reach"):
            dxpeditions.fetch("http://127.0.0.1:1/api/dxpeditions", "good")


class FilterTests(unittest.TestCase):
    def run_eval(self, spots, table):
        cfg = {**Station(call="N0CALL", grid="EN72").model_dump(), "nodes": {}, "dxpeditions": table}
        f = {**Filters(profile="All spots", modes=["FT8"], bands=["20m"]).model_dump(),
             "sources": ["Cluster", "WSJT-X", "RBN"]}
        return evaluate(spots, cfg, f, None, CATALOG, set(), NOW)

    def spot(self, i, call, khz, mode, est):
        return dict(id=i, call=call, spotter="K8XX", source="Cluster", khz=khz, mode=mode, mode_est=est,
                    snr=None, time=NOW - 60, grid="")

    def test_guessed_mode_doesnt_hide_a_dxpedition(self):
        table = dxpeditions.active(LIST, TODAY)
        spots = [
            self.spot(1, "9L1YXX", 14090.0, "Unknown", False),  # Fox/Hound off the FT8 frequency
            self.spot(2, "6Y/W8ABC", 14035.0, "CW", True),       # mode guessed from the band plan
            self.spot(3, "W1AW", 14090.0, "Unknown", False),     # not on the list: still hidden
            self.spot(4, "6Y/W8ABC", 14250.0, "SSB", False),     # mode stated: the mode filter applies
        ]
        visible, _, audit = self.run_eval(spots, table)
        self.assertEqual({s["id"] for s in visible}, {1, 2})
        self.assertTrue(all(s["dxped"] for s in visible))
        self.assertIn("Mode disabled", next(s for s in audit if s["id"] == 3)["reasons"])
        self.assertIn("Mode disabled", next(s for s in audit if s["id"] == 4)["reasons"])

    def test_dxpeditions_sort_first(self):
        table = dxpeditions.active(LIST, TODAY)
        spots = [self.spot(1, "9L1YXX", 14074.0, "FT8", False),
                 dict(self.spot(2, "JA1ABC", 14074.0, "FT8", False), time=NOW - 5)]
        visible, _, _ = self.run_eval(spots, table)
        self.assertEqual([s["call"] for s in visible], ["9L1YXX", "JA1ABC"])


class FoxHoundTests(unittest.TestCase):
    def test_fox_hound_comments_are_ft8(self):
        for c in ["F/H up 1k", "FH", "Fox/Hound 14090", "SuperFox", "super fox", "fox QRV"]:
            self.assertEqual(modes.from_comment(c), "FT8", c)
        self.assertEqual(modes.from_comment("CW up 2"), "CW")
        self.assertIsNone(modes.from_comment("FOXTROT"))


if __name__ == "__main__":
    unittest.main()
