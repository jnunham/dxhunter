"""Chance of working a spotted station from your QTH right now.

A rule-of-thumb score from live evidence in the spots DX Hunter already
receives, on the same band over the last 20 minutes. In order of strength:

1. You decoded the station yourself (WSJT-X): the path to you is open now.
2. Skimmers within ~500 miles (800 km) of you hear it, and how strongly.
   Skimmers have better antennas than most of us, so the signal strength
   matters, not just the fact that they heard it.
3. Skimmers near the DX heard YOUR call (your CQs on RBN): your signal
   gets there. Propagation is not always two-way, so this counts on its own.
4. Skimmers near you hear other stations from the same DXCC entity: the
   band is open to that part of the world even if this station is weak.

It can't know about pile-ups, the DX's antenna or whether they listen split,
so it's a guide to "worth calling now", not a promise. Each score carries
the reasons behind it so you can judge for yourself.
"""

from collections import defaultdict

from .core import center, distance, band_of, receiver_grid
from .modes import WEAK_SIGNAL

WINDOW = 20 * 60
NEAR_KM = 800  # "near you": about 500 miles
FAR_SIDE_KM = 2500  # "near the DX": within this of its entity's centre


def _ago(seconds):
    m = int(seconds // 60)
    return "just now" if m < 1 else f"{m} min ago"


def _strength(mode, snr):
    """0..1 for how comfortably a skimmer heard it (higher = easier for you)."""
    if snr is None:
        return 0.5
    if mode in WEAK_SIGNAL:  # WSJT-X style, -24 (limit) .. +10
        return max(0.0, min(1.0, (snr + 20) / 25))
    return max(0.0, min(1.0, (snr - 5) / 25))  # RBN CW/RTTY dB above noise, 5 .. 30


def build_index(spots, config, catalog, now):
    """One pass over recent spots, reused for every row on the screen."""
    home = center(config.get("grid", ""))
    me = (config.get("call") or "").upper()
    idx = dict(
        home=home,
        reverse={},  # (entity, band) -> evidence for this snapshot only
        mine=defaultdict(list),  # (call, band) -> [(snr, mode, t)] my own decodes
        near=defaultdict(list),  # (call, band) -> [(snr, mode, t, spotter, km)]
        heard_me=defaultdict(list),  # band -> [(point, spotter, t)]
        entity_near=defaultdict(set),  # (dxcc, band) -> calls heard near me
    )
    if not home:
        return idx
    for s in spots:
        age = now - s["time"]
        if age > WINDOW or age < -120:
            continue
        band = band_of(s["khz"])
        if s["source"] == "WSJT-X":
            if s["spotter"] == me:
                idx["mine"][(s["call"], band)].append((s["snr"], s["mode"], s["time"]))
            continue
        point = center(receiver_grid(s, config))
        if not point:
            continue
        if me and s["call"] == me:
            idx["heard_me"][band].append((point, s["spotter"], s["time"]))
            continue
        km = distance(home, point)
        if km <= NEAR_KM:
            idx["near"][(s["call"], band)].append(
                (s["snr"], s["mode"], s["time"], s["spotter"], km)
            )
            code = config["overrides"].get(s["call"]) or catalog.resolve(s["call"])
            if code:
                idx["entity_near"][(code, band)].add(s["call"])
    return idx


def _reverse_path(idx, code, band, where):
    """Share receiver counts and latest report across calls in the same entity."""
    cache = idx["reverse"]
    key = (code, band)
    if key not in cache:
        receivers = set()
        latest = None
        for report in idx["heard_me"].get(band, ()):
            point, spotter, timestamp = report
            if distance(where, point) <= FAR_SIDE_KM:
                receivers.add(spotter)
                if latest is None or timestamp > latest[2]:
                    latest = report
        cache[key] = len(receivers), latest
    return cache[key]


def chance(row, idx, catalog, now):
    """Score 0-100, a label and the reasons, for one visible spot."""
    if not idx["home"]:
        return dict(score=None, label="Set grid", reasons=["Enter your grid in Station settings"])
    call, band, code = row["call"], row["band"], row.get("dxcc")
    score, reasons = 0.0, []

    mine = idx["mine"].get((call, band))
    if mine:
        snr, mode, t = max(mine, key=lambda m: m[2])
        score += 55 + 25 * _strength(mode, snr)
        reasons.append(f"You decoded it at {snr:+d} dB {_ago(now - t)}" if snr is not None else f"You decoded it {_ago(now - t)}")

    near = idx["near"].get((call, band), [])
    if near:
        best = max(near, key=lambda n: _strength(n[1], n[0]))
        rxs = {n[3] for n in near}
        part = 20 + 25 * _strength(best[1], best[0]) + 4 * min(len(rxs) - 1, 3)
        score += part if not mine else part / 3
        snr = f" (best {best[0]} dB at {best[3]})" if best[0] is not None else ""
        reasons.append(f"Heard by {len(rxs)} skimmer{'s' if len(rxs) > 1 else ''} within {NEAR_KM} km of you{snr}")

    where = catalog.where.get(code) if code else None
    if where:
        count, latest = _reverse_path(idx, code, band, where)
        if latest:
            score += 20 + 3 * min(count - 1, 5)
            reasons.append(f"Your signal was heard near it by {latest[1]} {_ago(now - latest[2])}")

    if (mine or near) and any(r.startswith("Your signal") for r in reasons):
        score += 10  # confirmed both ways: they reach you and you reach them

    if code and not mine and not near:
        others = idx["entity_near"].get((code, band), set()) - {call}
        if others:
            score += 10 + 3 * min(len(others) - 1, 5)
            reasons.append(
                f"Skimmers near you hear {len(others)} other station{'s' if len(others) > 1 else ''} from {catalog.names.get(code, 'there')}"
            )

    if not reasons:
        return dict(
            score=None,
            label="No data",
            reasons=["Nothing heard on this path in the last 20 minutes from you or skimmers near you"],
        )
    score = round(min(95.0, score))
    label = "Good" if score >= 65 else "Fair" if score >= 35 else "Low"
    return dict(score=score, label=label, reasons=reasons)
