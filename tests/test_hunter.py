import asyncio
import csv
import json
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from app.config import Filters, Station
from app.core import Catalog, award_reason, center, evaluate
from app.feeds import Receiver, cluster
from app.geo import region
from app.main import app
from app.service import ASSETS, Service
from app.wavelog import records, synchronize
from cryptography.fernet import Fernet

with (ASSETS / "cty.csv").open(encoding="utf8") as f:
    CATALOG = Catalog(json.loads((ASSETS / "entities.json").read_text()), csv.reader(f))


def spot(i=1, rx="W9RX", source="RBN"):
    return dict(
        id=i,
        call="JA1XYZ",
        khz=14074.5,
        mode="FT8",
        spotter=rx,
        source=source,
        time=1700000000 + i,
        snr=-11,
        grid="",
    )


def exported(adif, cursor=127):
    return dict(status="successful", exported_qsos=1, lastfetchedid=cursor, adif=adif)


def end(cursor):
    return dict(status="successful", exported_qsos=0, lastfetchedid=cursor, adif=None)


def http_fixture(url, data=None):
    if data is None:
        return [
            dict(station_id="2", station_profile_name="Home"),
            dict(station_id=7, station_profile_name="Portable"),
        ]
    if data["fetchfromid"]:
        return end(data["fetchfromid"])
    fields = "<CALL:6>JA1XYZ<DXCC:3>339"
    if data["station_id"] == 2:
        return exported(fields + "<BAND:3>40M<MODE:3>SSB<QSL_RCVD:1>Y<EOR>")
    return exported(
        fields + "<BAND:3>10M<MODE:4>MFSK<SUBMODE:3>FT4<LOTW_QSL_RCVD:1>Y<EOR>"
    )


class Awards(unittest.TestCase):
    def test_all_locations_cross_band_and_mode(self):
        result = synchronize("http://fixture", "key", request=http_fixture)
        self.assertEqual(result["qsos"], 2)
        self.assertEqual(set(result["stations"]), {2, 7})
        a = result["awards"]
        for profile in ("ATNO", "All-time unconfirmed", "Digital DXCC needed"):
            self.assertTrue(award_reason(profile, 339, "20m", "FT8", a))
        self.assertFalse(
            award_reason("Band-specific DXCC needed", 339, "20m", "FT8", a)
        )
        self.assertTrue(award_reason("Band-specific DXCC needed", 339, "40m", "CW", a))

    def test_worked_without_confirmation(self):
        awards = {"339": {"confirmed": False, "bands": [], "digital": False}}
        self.assertTrue(award_reason("ATNO", 339, "20m", "FT8", awards))
        self.assertFalse(
            award_reason("All-time unconfirmed", 339, "20m", "FT8", awards)
        )

    def test_missing_snapshot_and_true_empty_are_distinct(self):
        self.assertTrue(award_reason("ATNO", 339, "20m", "FT8", None))
        self.assertFalse(award_reason("ATNO", 339, "20m", "FT8", {}))
        self.assertTrue(award_reason("ATNO", None, "20m", "FT8", {}))

    def test_each_page_validated(self):
        failures = [
            end(5),
            {},
            dict(status="failed"),
            exported("<CALL:3>ABC<EOR>"),
            exported("<CALL:3>ABC<DXCC:3>339"),
            exported("<CALL:3>ABC<DXCC:3>339<EOR>", 0),
        ]
        for p in failures:
            with self.subTest(p=p), self.assertRaises((ValueError, KeyError)):
                synchronize(
                    "http://fixture",
                    "key",
                    request=lambda u, d=None: p if d else http_fixture(u),
                )

    def test_adif_embedded_tags(self):
        self.assertEqual(
            list(records("Header<EOH><CALL:3>ABC<COMMENT:5><EOR><EOR>"))[0]["COMMENT"],
            "<EOR>",
        )


class Filtering(unittest.TestCase):
    def run_filter(self, spots, **changes):
        cfg = Station().model_dump()
        cfg.update(
            grid="EN52",
            receivers={"W9RX": {"grid": "EN61fv"}, "W6RX": {"grid": "CM87"}},
        )
        return evaluate(
            spots,
            cfg,
            {**Filters().model_dump(), **changes},
            {},
            CATALOG,
            set(),
            1700000010,
        )

    def test_geo_before_dedup_both_arrival_orders(self):
        outside, inside = spot(2, "W6RX"), spot()
        for pair in ([outside, inside], [inside, outside]):
            rows, counts, audit = self.run_filter(pair, regions=["US-IL"])
            self.assertEqual([r["id"] for r in rows], [1])
            self.assertEqual(sum(counts.values()), 1)
            self.assertIn(
                "Receiver region", next(r for r in audit if r["id"] == 2)["reasons"][0]
            )

    def test_unknown_receiver_visible_and_never_uses_dx_coords(self):
        rows, counts, _ = self.run_filter([spot(rx="UNKNOWN")], radius=300)
        self.assertFalse(rows)
        self.assertEqual(counts["Unknown receiver location"], 1)
        self.assertIsNone(self.run_filter([spot(rx="UNKNOWN")])[0][0]["distance"])

    def test_own_decode_wins_over_newer_cluster(self):
        rows, counts, _ = self.run_filter([spot(1, source="WSJT-X"), spot(5)])
        self.assertEqual(rows[0]["source"], "WSJT-X")
        self.assertEqual(counts["Duplicate"], 1)

    def test_reason_lists_cover_all_active_filters(self):
        rows, _, audit = self.run_filter(
            [spot()], block=["W9RX"], snr=0, lotw=True, sources=[]
        )
        self.assertFalse(rows)
        self.assertEqual(len(audit[0]["reasons"]), 4)

    def test_entity_exceptions_and_portable(self):
        self.assertEqual(CATALOG.resolve("DX0JP"), 247)
        self.assertIsNone(CATALOG.resolve("N0CALL/MM"))

    def test_geography(self):
        for coords, code in [
            ((42.33, -83.05), "US-MI"),
            ((41.5, -81.69), "US-OH"),
            ((39.77, -86.16), "US-IN"),
            ((41.88, -87.63), "US-IL"),
            ((43.07, -89.4), "US-WI"),
            ((43.65, -79.38), "CA-ON"),
        ]:
            self.assertEqual(region(coords)["region"], code)
        self.assertIsNone(center("Z999"))


def string(s):
    value = s.encode()
    return struct.pack(">I", len(value)) + value


def packet(kind):
    return struct.pack(">III", 0xADBCCBDA, 3, kind) + string("WSJT-X")


class Feeds(unittest.TestCase):
    def test_live_dxspider_bell_suffix(self):
        row = cluster(
            "DX de KO4USA:    14275.0  KR9K         POTA                           2122Z\a\a\r\n",
            "Cluster",
            86400,
        )
        # No mode in the comment: guessed from the 20 m phone segment, and marked.
        self.assertEqual(
            (row["call"], row["spotter"], row["mode"], row["mode_est"]),
            ("KR9K", "KO4USA", "SSB", True),
        )

    def test_cluster(self):
        row = cluster("DX de W9RX-#: 14074.0 JA1XYZ FT8 -17 dB CQ 2359Z", "RBN", 86402)
        self.assertEqual(row["spotter"], "W9RX")
        self.assertEqual(row["snr"], -17)
        self.assertEqual(row["time"], 86340)
        self.assertIsNone(cluster("login:", "RBN", 0))

    def test_binary_status_decode_and_sender_isolation(self):
        seen, errors = [], []
        cfg = Station(call="N0CALL", wsjt_ip="127.0.0.1").model_dump()
        adapter = Receiver(lambda: cfg, seen.append, {}, lambda *a: errors.append(a))
        addr = ("127.0.0.1", 4532)
        status = (
            packet(1)
            + struct.pack(">Q", 14074000)
            + b"".join(string(v) for v in ("FT8", "", "", "FT8"))
        )
        status += (
            struct.pack(">???II", False, False, True, 1000, 1200)
            + string("N0CALL")
            + string("FN31")
        )
        decode = (
            packet(2)
            + struct.pack(">?IidI", True, 12345000, -15, 0.2, 750)
            + string("~")
            + string("CQ JA1XYZ PM95")
            + b"\0\0"
        )
        adapter.datagram_received(decode, addr)
        adapter.datagram_received(status, addr)
        adapter.datagram_received(decode, ("192.0.2.77", 22))
        adapter.datagram_received(decode, addr)
        adapter.datagram_received(decode[:-1] + b"\1", addr)
        self.assertEqual(len(errors), 3)
        self.assertEqual(
            (seen[0]["call"], seen[0]["grid"], seen[0]["khz"]),
            ("JA1XYZ", "FN31", 14074.75),
        )
        self.assertEqual(len(seen), 1)


class Api(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = Path(self.tmp.name)
        (p / "admin.password").write_text("test-password-012345")
        (p / "encryption.key").write_bytes(Fernet.generate_key())
        self.store = Service(p, p)
        app.state.svc = self.store
        app.state.setup_lock = asyncio.Lock()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            auth=("admin", "test-password-012345"),
            headers={"X-DX-Hunter": "1"},
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.store.stop()
        self.tmp.cleanup()

    async def test_auth_csrf_and_secret_handling(self):
        self.assertEqual(
            (await self.client.get("/api/settings", auth=None)).status_code, 401
        )
        self.assertEqual(
            (
                await self.client.post("/api/sync", headers={"X-DX-Hunter": ""})
            ).status_code,
            403,
        )
        request = {"station": Station().model_dump(), "key": "sample-read-only-key"}
        self.assertEqual(
            (await self.client.put("/api/station", json=request)).status_code, 200
        )
        self.assertNotIn(request["key"], self.store.db.get("credential"))
        self.assertNotIn(request["key"], (await self.client.get("/api/settings")).text)

    async def test_display_api(self):
        from app.integration import events

        url = "/api/v1/opportunities"
        for path in (url, url + "/stream"):
            self.assertEqual((await self.client.get(path, auth=None)).status_code, 401)
        for limit in (0, 251):
            self.assertEqual((await self.client.get(f"{url}?limit={limit}")).status_code, 422)
        self.store.filters = Filters(profile="All spots").model_dump()
        for call in ("JA1XYZ", "JA2XYZ"):
            self.store.add(dict(spot(), call=call, time=time.time()))
        with patch("app.odds.build_index", side_effect=AssertionError):
            data = (await self.client.get(url + "?limit=1")).json()
            self.assertEqual(data["visible"], 2)
            self.assertEqual(len(data["spots"]), 1)
            self.assertNotIn("chance", data["spots"][0])
            stream = events(self.store, 1)
            self.assertEqual(json.loads((await anext(stream))[6:]), data)
            await stream.aclose()
        full = (await self.client.get("/api/dashboard")).json()
        self.assertIn("chance", full["spots"][0])
        self.assertEqual(data["spots"][0]["call"], full["spots"][0]["call"])

    async def test_preview_and_watches(self):
        self.store.filters = Filters(profile="All spots").model_dump()
        self.store.add(dict(spot(), time=time.time()))
        preview = "/api/filters/preview"
        watch = "/api/v1/opportunities/watchlist"
        self.assertEqual((await self.client.post(preview, json={}, auth=None)).status_code, 401)
        self.assertEqual((await self.client.put(watch, json={"rules": []}, auth=None)).status_code, 401)
        filters = dict(self.store.filters, bands=["40m"])
        self.assertEqual((await self.client.post(preview, json=filters)).json()["visible"], 0)
        self.assertIn("20m", self.store.filters["bands"])
        for rule in ("call:JA1XYZ", "entity:339", "band:339:20m", "mode:FT8"):
            result = await self.client.put(watch, json={"rules": [rule]})
            self.assertEqual(result.status_code, 200)
            current = (await self.client.get("/api/v1/opportunities")).json()
            self.assertTrue(current["spots"][0]["watched"])
        full = (await self.client.get("/api/dashboard")).json()
        self.assertEqual(full["watches"], ["mode:FT8"])
        self.assertNotIn("reports", full["spots"][0])
        url = "/api/reports?call=JA1XYZ&band=20m&mode=FT8"
        self.assertEqual((await self.client.get(url, auth=None)).status_code, 401)
        self.assertEqual((await self.client.get(url)).json()[0][0], "W9RX")
        self.assertEqual(len(full["spots"][0]["position"]), 2)
        await self.client.put(watch, json={"rules": []})
        current = (await self.client.get("/api/v1/opportunities")).json()
        self.assertNotIn("watched", current["spots"][0])

    async def test_inflight_invalidation(self):
        import threading
        from app import snapshots

        entered, resume = threading.Event(), threading.Event()
        build = snapshots.build

        def delayed(*args):
            entered.set()
            if not resume.wait(5):
                raise TimeoutError()
            return build(*args)

        with patch("app.snapshots.build", side_effect=delayed) as worker:
            readers = [asyncio.create_task(self.store.views.get(self.store)) for _ in range(5)]
            self.assertTrue(await asyncio.to_thread(entered.wait, 3))
            self.store.filters = Filters(profile="All spots").model_dump()
            self.store.views.invalidate()
            resume.set()
            views = await asyncio.gather(*readers)
            self.assertEqual(worker.call_count, 2)
            self.assertTrue(all(v is views[0] for v in views))
            self.assertEqual(views[0].filters["profile"], "All spots")

    async def test_incremental_expiry_and_invalidation(self):
        from app import core

        s = self.store
        s.filters = Filters(profile="All spots").model_dump()
        s.add(dict(spot(), time=time.time()))
        with patch("app.core.classify", wraps=core.classify) as classify:
            first = await s.views.get(s)
            s.views.current = None
            s.add(dict(spot(), time=time.time()))
            second = await s.views.get(s)
            self.assertEqual(classify.call_count, 2)
            self.assertEqual(first.visible[0]["reasons"], [])
            self.assertEqual(len(second.visible), 1)
            s.views.current = None
            with patch("app.snapshots.time.time", return_value=time.time() + s.filters["age"] + 10):
                self.assertFalse((await s.views.get(s)).visible)
            self.assertEqual(classify.call_count, 2)
            s.views.invalidate()
            self.assertEqual(len((await s.views.get(s)).visible), 1)
            self.assertEqual(classify.call_count, 4)

    async def test_presets_inspection_and_persistence(self):
        f = Filters(profile="All spots").model_dump()
        await self.client.post("/api/profiles", json={"name": "Evening", "filters": f})
        self.assertEqual(
            (await self.client.put("/api/filters", json=f)).status_code, 200
        )
        row = spot()
        row["time"] = time.time()
        self.store.add(row)
        self.store.flush()
        d = (await self.client.get("/api/dashboard")).json()
        self.assertIsNone(d["stats"])
        self.assertEqual(d["spots"][0]["entity"], "Japan")
        self.assertEqual(
            (await self.client.get("/api/inspect?q=JA1XYZ")).json()["total"], 1
        )
        self.assertEqual(self.store.db.get("profiles")["Evening"], f)
        self.assertEqual(self.store.db.recent()[0]["call"], "JA1XYZ")

    async def test_failed_sync_preserves_last_complete_snapshot(self):
        old = synchronize("http://fixture", "k", request=http_fixture)
        old["time"] = time.time()
        self.store.snapshot = old
        self.store.db.put(
            snapshot=old, credential=self.store.cipher.encrypt(b"k").decode()
        )

        def partial_failure(url, data=None):
            if data and data["station_id"] == 7:
                raise ConnectionError()
            return http_fixture(url, data)

        with patch(
            "app.service.wavelog.synchronize",
            side_effect=lambda u, k, e, **options: synchronize(
                u, k, e, partial_failure
            ),
        ):
            task = asyncio.create_task(self.store.sync_loop())
            try:
                async with asyncio.timeout(3):
                    while not self.store.sync_state.startswith("Failed"):
                        await asyncio.sleep(0.01)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(self.store.db.get("snapshot")["awards"], old["awards"])
        self.assertEqual(
            (await self.client.get("/api/dashboard")).json()["stats"]["confirmed"], 1
        )


class SetupApi(unittest.IsolatedAsyncioTestCase):
    """First launch: no login exists until the wizard is completed."""

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.svc = Service(Path(self.tmp.name))
        app.state.svc = self.svc
        app.state.setup_lock = asyncio.Lock()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-DX-Hunter": "1"},
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.svc.stop()
        self.tmp.cleanup()

    def body(self, **account):
        station = Station(
            call="N0CALL", grid="FN31pr", cluster_host="dx.example", feeds=["RBN"]
        ).model_dump()
        out = dict(station=station, filters=Filters(profile="All spots").model_dump())
        if account:
            out["account"] = account
        return out

    async def test_wizard_then_login(self):
        home = await self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("setup.js", home.text)
        self.assertEqual((await self.client.get("/api/settings")).status_code, 409)
        state = (await self.client.get("/api/setup/state")).json()
        self.assertTrue(state["needs_account"])
        self.assertEqual(state["station"]["call"], "")
        self.assertEqual(
            (await self.client.post("/api/setup", json=self.body())).status_code, 422
        )
        short = self.body(username="admin", password="short")
        self.assertEqual(
            (await self.client.post("/api/setup", json=short)).status_code, 422
        )
        ok = self.body(username="op", password="a-long-password")
        self.assertEqual(
            (await self.client.post("/api/setup", json=ok)).status_code, 200
        )
        self.assertTrue(self.svc.configured)
        self.assertEqual((await self.client.get("/api/settings")).status_code, 401)
        self.assertEqual((await self.client.get("/api/setup/state")).status_code, 401)
        again = self.body(username="intruder", password="another-password")
        self.assertEqual(
            (await self.client.post("/api/setup", json=again)).status_code, 401
        )
        authed = await self.client.get("/api/settings", auth=("op", "a-long-password"))
        self.assertEqual(authed.json()["station"]["call"], "N0CALL")
        self.assertEqual(authed.json()["station"]["cluster_host"], "dx.example")
        self.assertNotIn("a-long-password", json.dumps(self.svc.db.get("auth")))

    async def test_nearest_skimmers_sorted(self):
        self.svc.nodes = {
            "FAR": {"grid": "PM95", "zone": "25"},
            "NEAR": {"grid": "FN31", "zone": "5"},
        }
        r = await self.client.get("/api/setup/nodes?grid=FN31pr")
        self.assertEqual([n["call"] for n in r.json()["nodes"]], ["NEAR", "FAR"])
        bad = await self.client.get("/api/setup/nodes?grid=nope")
        self.assertEqual(bad.status_code, 422)
