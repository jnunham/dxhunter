"""One on-demand builder per station. Only the event loop publishes completed views."""

import asyncio
import time
from dataclasses import dataclass

from . import dxpeditions, odds
from .core import evaluate, source_summary


# Reasons a spot is hidden that its spotter's location can't change: no
# point looking those spotters up.
UNRELATED = {
    "Spot expired",
    "Source disabled",
    "Band disabled",
    "Mode disabled",
    "SNR below threshold or missing",
    "LoTW activity unverified",
    "Spotter blocked",
    "Entity worked on some band or mode",
    "Entity confirmed on some band or mode",
    "Spot is not digital",
    "Digital DXCC confirmed",
    "DXCC confirmed on this band",
    "Awaiting complete logbook",
    "DXCC unresolved",
}


@dataclass
class View:
    now: float
    spots: tuple
    config: dict
    filters: dict
    visible: list
    counts: dict
    audit: list
    stats: dict | None
    awards: dict | None
    detailed: tuple | None = None

    def details(self, catalog):
        index = odds.build_index(self.spots, self.config, catalog, self.now)
        rows = []
        for row in self.visible[:250]:
            code = row["dxcc"]
            award = (self.awards or {}).get(str(code))
            state = ("Unknown" if self.awards is None or not code else
                     "Not worked" if not award else
                     "Confirmed" if award["confirmed"] else "Worked")
            rows.append(dict(row, chance=odds.chance(row, index, catalog, self.now),
                             position=catalog.where.get(code), award=state))
        return rows, source_summary(self.audit, self.filters)


def build(now, spots, config, filters, awards, catalog, lotw, prepared):
    visible, counts, audit = evaluate(
        spots, config, filters, awards, catalog, lotw, now, prepared
    )
    missing = {row["spotter"] for row in audit
               if row["source"] == "Cluster" and row["location"] == "Unknown"
               and UNRELATED.isdisjoint(row["reasons"])}
    stats = None
    if awards is not None:
        active = [a for k, a in awards.items() if int(k) in catalog.names]
        confirmed = sum(a["confirmed"] for a in active)
        stats = dict(worked=len(active), confirmed=confirmed,
                     unconfirmed=len(active) - confirmed, atno=len(catalog.names) - len(active))
    return View(now, spots, config, filters, visible, counts, audit, stats, awards), missing


class Snapshots:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.version = 0
        self.invalidate()

    def invalidate(self):
        # Replace objects rather than mutating anything an in-flight worker reads.
        self.version += 1
        self.current = None
        self.prepared = {}
        self.references = None

    async def get(self, service, *, details=False):
        async with self.lock:
            while True:
                version = self.version
                now = time.time()
                view = self.current
                if view is None or not 0 <= now - view.now < 3:
                    nodes = service.nodes if now - service.db.get("nodes_time", 0) < 86400 else {}
                    grids = service.locator.grids()
                    active = dxpeditions.active(service.db.get("dxped_list"))
                    refs = (nodes, grids, active)
                    spots = tuple(reversed(service.spots))
                    # A bounded copy also isolates cancelled workers from later builds.
                    prepared = {}
                    if refs == self.references and spots:
                        oldest = spots[-1]["id"]
                        prepared = {k: v for k, v in self.prepared.items() if k >= oldest}
                    cfg = dict(service.cfg, nodes=nodes, spotters=grids, dxpeditions=active)
                    awards = service.snapshot["awards"] if service.snapshot else None
                    view, missing = await asyncio.to_thread(
                        build, now, spots, cfg, service.filters, awards,
                        service.catalog, service.lotw, prepared
                    )
                    if version != self.version:
                        continue
                    for call in missing:
                        service.locator.want(call)
                    self.current, self.prepared, self.references = view, prepared, refs
                if details and view.detailed is None:
                    result = await asyncio.to_thread(view.details, service.catalog)
                    if version != self.version:
                        continue
                    view.detailed = result
                return view
