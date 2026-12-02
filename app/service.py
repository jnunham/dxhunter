import asyncio
import csv
import hashlib
import json
import os
import secrets
import time
from collections import Counter, deque
from pathlib import Path
from urllib.error import HTTPError

from cryptography.fernet import Fernet

from . import bootstrap, feeds, odds, reference, wavelog
from .config import Filters, Station
from .core import SOURCES, Catalog, evaluate
from .feeds import Receiver, listen_cluster
from .store import Store

ASSETS = Path(__file__).parent


def log(event, **fields):
    print(json.dumps(dict(timestamp=time.time(), event=event, **fields)), flush=True)


class Service:
    def __init__(self, data, legacy_secrets=None):
        data.mkdir(parents=True, exist_ok=True)
        if legacy_secrets and not legacy_secrets.is_dir():
            legacy_secrets = None
        self.db = Store(data / "hunter.sqlite")
        self.cipher = Fernet(bootstrap.encryption_key(data, legacy_secrets))
        # Installs made by the original installer kept a generated password
        # in a file. It keeps working until a password is set in the wizard.
        self.legacy_password = bootstrap.legacy_password(data, legacy_secrets)
        self.verified = set()
        stored = self.db.get("station")
        self.cfg = {**Station().model_dump(), **(stored or {})}
        self.filters = {**Filters().model_dump(), **self.db.get("filters", {})}
        self.presets = self.db.get("profiles", {})
        self.migrate(stored)
        self.snapshot = self.db.get("snapshot")
        self.sync_state = self.db.get("sync_state", "Waiting for API key")
        entities = json.loads((ASSETS / "entities.json").read_text())
        with (ASSETS / "cty.csv").open(encoding="utf-8") as f:
            self.catalog = Catalog(entities, csv.reader(f))
        self.countries = self.catalog.country_by_primary_prefix
        self.spots = deque(self.db.recent(), maxlen=12000)
        self.seq = self.spots[-1]["id"] if self.spots else 0
        self.pending = []
        self.sources = dict.fromkeys(SOURCES, "Starting")
        self.last = {}
        self.nodes = self.db.get("nodes", {})
        self.lotw = set(self.db.get("lotw", []))
        self.refs = {}
        self.drops = Counter()
        self.raw = deque(maxlen=100)
        self.cache = None
        self.trigger = asyncio.Event()
        self.busy = False
        self.jobs = []
        self.wsjt_senders = {}

    def migrate(self, stored):
        """Upgrade settings written by earlier single-station releases."""
        old = "WA9PIE-2"
        changed = False
        if stored is not None and old in stored.get("feeds", []):
            self.cfg["feeds"] = [
                "Cluster" if f == old else f for f in self.cfg["feeds"]
            ]
            if not stored.get("cluster_host"):
                self.cfg.update(cluster_host="hrd.wa9pie.net", cluster_port=8000)
            changed = True
        for f in [self.filters, *self.presets.values()]:
            if old in f.get("sources", []):
                f["sources"] = ["Cluster" if x == old else x for x in f["sources"]]
                changed = True
        if changed:
            self.db.put(station=self.cfg, filters=self.filters, profiles=self.presets)
        if stored and stored.get("call") and self.db.get("setup_complete") is None:
            # A station configured before the wizard existed is already set up.
            self.db.put(setup_complete=True)

    # ---- web login -------------------------------------------------------
    @property
    def auth(self):
        return self.db.get("auth")

    @property
    def has_login(self):
        return bool(self.auth or self.legacy_password)

    @property
    def configured(self):
        return self.has_login and bool(self.db.get("setup_complete"))

    def check_login(self, username, password):
        record = self.auth
        if record:
            token = (
                record["hash"],
                username,
                hashlib.sha256(password.encode()).hexdigest(),
            )
            if token in self.verified:
                return True
            ok = username == record["username"] and bootstrap.verify_password(
                password, record
            )
            if ok:
                if len(self.verified) > 32:
                    self.verified.clear()
                self.verified.add(token)
            return ok
        if self.legacy_password:
            return username == "admin" and secrets.compare_digest(
                password.encode(), self.legacy_password.encode()
            )
        return False

    def set_login(self, username, password):
        record = bootstrap.hash_password(password)
        record["username"] = username
        self.db.put(auth=record)
        self.verified.clear()
        self.legacy_password = ""

    def add(self, s):
        self.seq += 1
        s["id"] = self.seq
        self.last[s["source"]] = time.time()
        self.pending.append(s)
        self.spots.append(s)
        if len(self.pending) >= 500:
            self.flush()

    def flush(self):
        self.db.append(self.pending)
        self.pending.clear()

    def drop(self, source, reason, sample):
        self.drops[source + " · " + reason] += 1
        self.raw.appendleft(
            dict(source=source, reason=reason, sample=sample, time=time.time())
        )

    def view(self):
        now = time.time()
        if self.cache and now - self.cache[0] < 3:
            return self.cache[1]
        cfg = {
            **self.cfg,
            "nodes": self.nodes if now - self.db.get("nodes_time", 0) < 86400 else {},
        }
        awards = self.snapshot["awards"] if self.snapshot else None
        result = evaluate(
            reversed(self.spots),
            cfg,
            self.filters,
            awards,
            self.catalog,
            self.lotw,
            now,
        )
        index = odds.build_index(reversed(self.spots), cfg, self.catalog, now)
        for row in result[0][:250]:
            row["chance"] = odds.chance(row, index, self.catalog, now)
        self.cache = now, result
        return result

    async def sync_loop(self):
        while True:
            self.trigger.clear()
            token = self.db.get("credential")
            config = self.cfg
            if token:
                self.busy = True
                self.sync_state = "Synchronizing"
                try:
                    key = self.cipher.decrypt(token.encode()).decode()
                    result = await asyncio.to_thread(
                        wavelog.synchronize,
                        config["url"],
                        key,
                        config["extra"],
                        excluded=config.get("excluded", []),
                    )
                    if self.trigger.is_set():
                        continue
                    result["time"] = time.time()
                    self.db.put(snapshot=result, sync_state="Current")
                    self.snapshot = result
                    self.sync_state = "Current"
                    self.cache = None
                    log(
                        "sync_complete",
                        locations=len(result["stations"]),
                        qsos=result["qsos"],
                    )
                except Exception as exc:
                    if self.trigger.is_set():
                        continue
                    detail = (
                        "HTTP " + str(exc.code)
                        if isinstance(exc, HTTPError)
                        else type(exc).__name__
                    )
                    if type(exc) is ValueError and str(exc).startswith(
                        (
                            "QSO ",
                            "No visible",
                            "Export cursor",
                            "Invalid empty",
                            "Wavelog export",
                        )
                    ):
                        detail = str(exc)
                    self.sync_state = "Failed · " + detail
                    self.db.put(sync_state=self.sync_state)
                    log("sync_failed", reason=detail)
                finally:
                    self.busy = False
            try:
                delay = 3600 if self.sync_state == "Current" else 900
                await asyncio.wait_for(self.trigger.wait(), delay)
            except TimeoutError:
                pass

    async def refresh(self, name, interval, loader):
        while True:
            stamp = self.db.get(name + "_time", 0)
            delay = stamp + interval - time.time()
            if delay > 0:
                self.refs[name] = "Cached"
                await asyncio.sleep(delay)
            try:
                value = await asyncio.to_thread(loader)
                self.db.put(**{name: value, name + "_time": time.time()})
                if name == "lotw":
                    self.lotw = set(value)
                else:
                    self.nodes = value
                self.cache = None
                self.refs[name] = "Current"
                log("reference_updated", name=name, records=len(value))
            except Exception as exc:
                self.refs[name] = "Refresh failed · " + type(exc).__name__
                log("reference_failed", name=name, error=type(exc).__name__)
                await asyncio.sleep(900)

    async def udp(self):
        port = int(os.environ.get("DXH_UDP_PORT", "2237"))
        while True:
            transport = None
            want = (self.cfg.get("wsjt_group", ""), self.cfg.get("wsjt_iface", ""))
            try:
                receiver = Receiver(lambda: self.cfg, self.add, self.sources, self.drop)
                self.wsjt_senders = receiver.senders
                sock = feeds.udp_socket(port, *want)
                (
                    transport,
                    _,
                ) = await asyncio.get_running_loop().create_datagram_endpoint(
                    lambda: receiver, sock=sock
                )
                self.sources["WSJT-X"] = (
                    "Listening · multicast " + want[0] + ":" + str(port)
                    if want[0]
                    else "Listening · UDP " + str(port)
                )
                log("wsjtx_listening", port=port, group=want[0] or None)
                # Rejoin when the group or interface is changed in the UI.
                while not receiver.closed.is_set():
                    now = (
                        self.cfg.get("wsjt_group", ""),
                        self.cfg.get("wsjt_iface", ""),
                    )
                    if now != want:
                        break
                    try:
                        await asyncio.wait_for(receiver.closed.wait(), 2)
                    except TimeoutError:
                        pass
                else:
                    await asyncio.sleep(5)
                continue
            except OSError as exc:
                self.sources["WSJT-X"] = "UDP setup failed · " + (
                    exc.strerror or type(exc).__name__
                )
                log("wsjtx_failed", error=str(exc), group=want[0] or None)
                await asyncio.sleep(5)
            finally:
                if transport:
                    transport.close()

    async def writer(self):
        while True:
            await asyncio.sleep(3)
            self.flush()

    def start(self):
        tasks = [
            self.writer(),
            self.sync_loop(),
            self.udp(),
            self.refresh("lotw", 604800, reference.lotw_users),
            self.refresh("nodes", 3600, lambda: reference.nodes(self.countries)),
        ]
        tasks.extend(
            listen_cluster(s, lambda: self.cfg, self.add, self.sources, self.drop)
            for s in ("RBN", "Cluster")
        )
        self.jobs = [asyncio.create_task(t) for t in tasks]

    async def stop(self):
        for task in self.jobs:
            task.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)
        self.flush()
        self.db.db.close()
