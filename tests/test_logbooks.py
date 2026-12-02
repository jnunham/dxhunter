import asyncio
import csv
import json
import struct
import unittest

from app import logbook, modes
from app.core import Catalog
from app.feeds import Receiver, cluster
from app.service import ASSETS

with (ASSETS / "cty.csv").open(encoding="utf8") as f:
    CATALOG = Catalog(json.loads((ASSETS / "entities.json").read_text()), csv.reader(f))

# What a logger might write: lowercase tags, a comment header, line breaks,
# a UTF-8 name (lengths count bytes), no DXCC on one QSO, an SWL record.
NAME = "Müller".encode()
ADIF = (
    b"Exported by SomeLogger\n<adif_ver:5>3.1.4 <programid:4>TEST <eoh>\n"
    b"<call:5>JA1AA <band:3>20m <mode:3>FT8 <dxcc:3>339 <qsl_rcvd:1>Y <qso_date:8>20260101 <eor>\n"
    b"<CALL:5>DL1XX <NAME:" + str(len(NAME)).encode() + b">" + NAME + b" <BAND:3>40M <MODE:2>CW <EOR>\n"
    b"<call:6>VK9XYZ <freq:6>21.074 <mode:4>MFSK <submode:3>FT4 <lotw_qsl_rcvd:1>V <eor>\n"
    b"<call:5>ZL1AA <band:3>20m <mode:3>SSB <swl:1>Y <eor>\n"
)


class Adif(unittest.TestCase):
    def test_any_logger_file(self):
        r = logbook.from_adif(ADIF, CATALOG, {})
        self.assertEqual(r["qsos"], 3)
        self.assertEqual(r["skipped"], 1)  # the SWL report
        ja = r["awards"]["339"]
        self.assertEqual((ja["confirmed"], ja["digital"], ja["bands"]), (True, True, ["20m"]))
        dl = r["awards"][str(CATALOG.resolve("DL1XX"))]
        self.assertFalse(dl["confirmed"])  # worked only
        vk = r["awards"][str(CATALOG.resolve("VK9XYZ"))]
        self.assertEqual((vk["bands"], vk["digital"]), (["15m"], True))  # band from FREQ, FT4 submode

    def test_not_adif(self):
        with self.assertRaises(ValueError):
            logbook.from_adif(b"<html>nope</html>", CATALOG, {})

    def test_live_qsos_merge(self):
        base = logbook.from_adif(ADIF, CATALOG, {})
        live = [dict(entity="1", call="VE1AA", band="20m", mode="FT8", date="", time=1000)]
        merged = logbook.merge(base, live, now=2000)
        self.assertIn("1", merged["awards"])
        self.assertFalse(merged["awards"]["1"]["confirmed"])
        self.assertEqual(merged["live_new"], 1)
        self.assertNotIn("1", base["awards"])  # base untouched
        old = logbook.merge(base, live, now=1000 + 50 * 86400)
        self.assertNotIn("1", old["awards"])  # expired
        self.assertIsNone(logbook.merge(None, []))


class Lotw(unittest.TestCase):
    def test_sync_uses_callsign_for_unconfirmed(self):
        report = (
            b"ARRL Logbook of the World Status Report\n<PROGRAMID:4>LoTW <APP_LoTW_NUMREC:1>2 <eoh>\n"
            b"<CALL:6>3B8XYZ <BAND:3>20M <MODE:3>FT8 <QSL_RCVD:1>Y <DXCC:3>165 <eor>\n"
            b"<CALL:5>JA1AA <BAND:3>40M <MODE:2>CW <QSL_RCVD:1>N <eor>\n"
        )
        r = logbook.lotw_synchronize("me", "pw", CATALOG, {}, fetch=lambda u, p: report)
        self.assertTrue(r["awards"]["165"]["confirmed"])
        self.assertFalse(r["awards"][str(CATALOG.resolve("JA1AA"))]["confirmed"])

    def test_empty_log(self):
        r = logbook.lotw_synchronize("me", "pw", CATALOG, {}, fetch=lambda u, p: b"<eoh>")
        self.assertEqual(r["qsos"], 0)

    def test_refused_login_is_html(self):
        class Fake:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def read(self, n):
                return b"<html><body>Username/password incorrect</body></html>"

        orig = logbook.urllib.request.urlopen
        logbook.urllib.request.urlopen = Fake
        try:
            with self.assertRaisesRegex(ValueError, "LoTW refused"):
                logbook.lotw_fetch("me", "bad")
        finally:
            logbook.urllib.request.urlopen = orig


def string(s):
    b = s.encode()
    return struct.pack(">I", len(b)) + b


class WsjtxLogged(unittest.TestCase):
    def test_logged_adif_message(self):
        got = []
        r = Receiver(
            lambda: dict(feeds=["WSJT-X"], wsjt_ip="", call="N0CALL"),
            lambda s: None,
            {},
            lambda *a: None,
            got.append,
        )
        record = "<adif_ver:5>3.1.0<EOH><call:5>JA1AA <band:3>20m <mode:3>FT8 <eor>"
        r.datagram_received(
            struct.pack(">III", 0xADBCCBDA, 3, 12) + string("WSJT-X") + string(record),
            ("127.0.0.1", 1),
        )
        self.assertEqual(got, [record])


class Modes(unittest.TestCase):
    def test_spellings(self):
        self.assertEqual(modes.canonical("psk31"), "PSK")
        self.assertEqual(modes.canonical("USB"), "SSB")
        self.assertEqual(modes.canonical("Digital voice"), "Digital voice")
        self.assertIsNone(modes.canonical("NOPE"))
        self.assertEqual(modes.from_adif("MFSK", "JS8"), "JS8")
        self.assertEqual(modes.from_adif("DIGITALVOICE", "DSTAR"), "Digital voice")

    def test_comment_then_frequency(self):
        self.assertEqual(cluster("DX de K1TTT-#: 7023.5 JA1AA CW 18 dB 22 WPM CQ 2359Z", "RBN", 86402)["mode"], "CW")
        row = cluster("DX de W1AW: 14074.5 JA1AA tnx 2359Z", "Cluster", 86402)
        self.assertEqual((row["mode"], row["mode_est"]), ("FT8", True))
        row = cluster("DX de W1AW: 7104.0 JA1AA olivia 8/250 2359Z", "Cluster", 86402)
        self.assertEqual((row["mode"], row["mode_est"]), ("Olivia", False))
        row = cluster("DX de W1AW: 14090.0 JA1AA 2359Z", "Cluster", 86402)
        self.assertEqual(row["mode"], "Unknown")  # data sub-band: no guess

    def test_every_mode_in_one_group(self):
        self.assertEqual(len(modes.ALL), len(set(modes.ALL)))
        self.assertTrue(modes.DIGITAL <= set(modes.ALL))


if __name__ == "__main__":
    unittest.main()
