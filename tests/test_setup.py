"""Generic-install pieces that need no web framework."""

import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import bootstrap
from app.config import Station
from app.feeds import address, login_for
from app.service import Service


class Secrets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_password_hash_roundtrip(self):
        record = bootstrap.hash_password("correct horse")
        self.assertTrue(bootstrap.verify_password("correct horse", record))
        self.assertFalse(bootstrap.verify_password("wrong", record))
        self.assertNotIn("correct horse", str(record))

    def test_key_and_tls_created_once(self):
        key = bootstrap.encryption_key(self.data)
        self.assertEqual(key, bootstrap.encryption_key(self.data))
        k1, c1 = bootstrap.tls_files(self.data)
        k2, c2 = bootstrap.tls_files(self.data)
        self.assertEqual(c1.read_bytes(), c2.read_bytes())
        self.assertEqual(k1.read_bytes(), k2.read_bytes())
        if os.name == "posix":  # Windows permissions are ACLs, not Unix mode bits.
            self.assertEqual(oct(k1.stat().st_mode & 0o777), "0o600")
        self.assertEqual(len(bootstrap.fingerprint(c1).split(":")), 32)

    def test_legacy_secret_directory_wins(self):
        legacy = self.data / "legacy"
        legacy.mkdir()
        (legacy / "encryption.key").write_bytes(b"legacy-key\n")
        (legacy / "admin.password").write_text("legacy-password-123\n")
        self.assertEqual(bootstrap.encryption_key(self.data, legacy), b"legacy-key")
        self.assertEqual(
            bootstrap.legacy_password(self.data, legacy), "legacy-password-123"
        )

    def test_missing_key_with_encrypted_credential_refuses(self):
        db = sqlite3.connect(self.data / "hunter.sqlite")
        db.execute("CREATE TABLE state(name TEXT PRIMARY KEY, body TEXT NOT NULL)")
        db.execute("INSERT INTO state VALUES('credential','\"x\"')")
        db.commit()
        db.close()
        with self.assertRaises(RuntimeError):
            bootstrap.encryption_key(self.data)


class FreshInstall(unittest.IsolatedAsyncioTestCase):
    async def test_defaults_are_blank_and_login_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = Service(Path(tmp))
            try:
                self.assertEqual(svc.cfg["call"], "")
                self.assertEqual(svc.cfg["url"], "")
                self.assertEqual(svc.cfg["cluster_host"], "")
                self.assertFalse(svc.has_login)
                self.assertFalse(svc.check_login("admin", ""))
                svc.set_login("op", "long-password-1")
                self.assertTrue(svc.check_login("op", "long-password-1"))
                self.assertTrue(svc.check_login("op", "long-password-1"))
                self.assertFalse(svc.check_login("admin", "long-password-1"))
            finally:
                await svc.stop()

    async def test_single_station_release_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = Service(Path(tmp))
            old = {**svc.cfg, "call": "N0CALL", "feeds": ["RBN", "WA9PIE-2"]}
            del old["cluster_host"], old["cluster_port"]
            svc.db.put(
                station=old,
                filters={**svc.filters, "sources": ["WA9PIE-2", "WSJT-X"]},
                profiles={"Night": {**svc.filters, "sources": ["WA9PIE-2"]}},
            )
            await svc.stop()
            svc = Service(Path(tmp))
            try:
                self.assertEqual(svc.cfg["feeds"], ["RBN", "Cluster"])
                self.assertEqual(svc.cfg["cluster_host"], "hrd.wa9pie.net")
                self.assertEqual(svc.filters["sources"], ["Cluster", "WSJT-X"])
                self.assertEqual(svc.presets["Night"]["sources"], ["Cluster"])
                self.assertTrue(svc.db.get("setup_complete"))
            finally:
                await svc.stop()


class ClusterTarget(unittest.TestCase):
    def test_cluster_is_user_configured(self):
        cfg = Station(call="N0CALL").model_dump()
        self.assertIsNone(address("Cluster", cfg))
        self.assertEqual(address("RBN", cfg)[1], 7001)
        cfg.update(cluster_host="dx.example", cluster_port=7300)
        self.assertEqual(address("Cluster", cfg), ("dx.example", 7300))
        self.assertEqual(login_for(cfg), "N0CALL")
        cfg["cluster_login"] = "N0CALL-9"
        self.assertEqual(login_for(cfg), "N0CALL-9")

    def test_blank_call_and_url_allowed_until_setup(self):
        Station(call="", url="")
        with self.assertRaises(ValueError):
            Station(call="not a call")


class BackupRoundTrip(unittest.IsolatedAsyncioTestCase):
    async def test_backup_restore(self):
        from app import backup

        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            svc = Service(Path(a))
            svc.db.put(station={**svc.cfg, "call": "N0CALL"})
            await svc.stop()
            out = io.BytesIO()
            with patch.object(backup, "DATA", Path(a)):
                backup.backup(out)
            out.seek(0)
            with patch.object(backup, "DATA", Path(b)):
                backup.restore(out)
            svc = Service(Path(b))
            try:
                self.assertEqual(svc.cfg["call"], "N0CALL")
                self.assertEqual(
                    (Path(a) / "secrets/encryption.key").read_bytes(),
                    (Path(b) / "secrets/encryption.key").read_bytes(),
                )
            finally:
                await svc.stop()


if __name__ == "__main__":
    unittest.main()


class WsjtxMulticast(unittest.IsolatedAsyncioTestCase):
    def test_group_must_be_multicast(self):
        self.assertEqual(Station(wsjt_group=" 239.255.0.1 ").wsjt_group, "239.255.0.1")
        self.assertEqual(Station(wsjt_group="").wsjt_group, "")
        with self.assertRaises(ValueError):
            Station(wsjt_group="192.0.2.1")

    async def test_joined_group_receives_and_shares_port(self):
        import asyncio
        import socket

        from app.feeds import Receiver, udp_socket

        got = []
        cfg = Station(call="N0CALL", wsjt_group="239.255.0.1").model_dump()
        rx = Receiver(lambda: cfg, got.append, {}, lambda *a: None)
        try:
            first = udp_socket(0, "239.255.0.1", "127.0.0.1")
            port = first.getsockname()[1]
            second = udp_socket(port, "239.255.0.1", "127.0.0.1")  # e.g. GridTracker
        except OSError as exc:
            self.skipTest("multicast unavailable here: " + str(exc))
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(lambda: rx, sock=first)
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton("127.0.0.1"))
        tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 0)
        tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
        try:
            tx.sendto(b"not wsjt-x", ("239.255.0.1", port))
            for _ in range(50):
                if rx.senders:
                    break
                await asyncio.sleep(0.02)
            # Blank sender filter: any source is accepted (then parsed).
            self.assertTrue(rx.senders)
            self.assertTrue(second.recv(64))
        finally:
            tx.close()
            second.close()
            transport.close()
