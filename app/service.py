import asyncio
import csv
import json
import time
from collections import Counter, deque
from pathlib import Path
from urllib.error import HTTPError

from cryptography.fernet import Fernet

from . import reference, wavelog
from .config import Filters, Station
from .core import SOURCES, Catalog, evaluate
from .feeds import ENDPOINTS, Receiver, listen_cluster
from .store import Store

ASSETS = Path(__file__).parent


def log(event, **fields):
    print(json.dumps(dict(timestamp=time.time(), event=event, **fields)), flush=True)


class Service:
    def __init__(self, data, secrets):
        self.db = Store(data / "hunter.sqlite")
        self.cipher = Fernet((secrets / "encryption.key").read_bytes().strip())
        self.password = (secrets / "admin.password").read_text().strip()
        if len(self.password) < 16:
            raise RuntimeError("Missing installation password")
        self.cfg = self.db.get("station", Station().model_dump())
        self.filters = self.db.get("filters", Filters().model_dump())
        self.snapshot = self.db.get("snapshot")
        self.sync_state = self.db.get("sync_state", "Waiting for API key")
        self.presets = self.db.get("profiles", {})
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
        while True:
            transport = None
            try:
                receiver = Receiver(lambda: self.cfg, self.add, self.sources, self.drop)
                (
                    transport,
                    _,
                ) = await asyncio.get_running_loop().create_datagram_endpoint(
                    lambda: receiver, local_addr=("0.0.0.0", 2237)
                )
                self.sources["WSJT-X"] = "Listening"
                await receiver.closed.wait()
            except OSError:
                self.sources["WSJT-X"] = "UDP bind failed · retrying"
            finally:
                if transport:
                    transport.close()
            await asyncio.sleep(5)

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
            for s in ENDPOINTS
        )
        self.jobs = [asyncio.create_task(t) for t in tasks]

    async def stop(self):
        for task in self.jobs:
            task.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)
        self.flush()
        self.db.db.close()
