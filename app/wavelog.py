"""Read-only Wavelog v1 client. Build the complete replacement in isolation."""

import json
import re
import urllib.request
from urllib.parse import quote

from .core import DIGITAL


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url, body, {"Accept": "application/json", "Content-Type": "application/json"}
    )
    with urllib.request.build_opener(
        urllib.request.ProxyHandler({}), NoRedirect()
    ).open(request, timeout=30) as response:
        data = response.read(16_000_001)
    if len(data) > 16_000_000:
        raise ValueError("Wavelog page too large")
    return json.loads(data)


TAG = re.compile(r"<(\w+)(?::(\d+)(?::[A-Z])?)?>", re.I)


def records(adif):
    start = re.search(r"<EOH>", adif, re.I)
    pos = start.end() if start else 0
    current = {}
    while pos < len(adif):
        match = TAG.search(adif, pos)
        if not match:
            if adif[pos:].strip():
                raise ValueError("Incomplete ADIF")
            break
        if adif[pos : match.start()].strip():
            raise ValueError("Invalid ADIF field boundary")
        field = match[1].upper()
        pos = match.end()
        if field == "EOR":
            if not current.get("CALL"):
                raise ValueError("QSO missing callsign")
            yield current
            current = {}
        elif match[2] is not None:
            end = pos + int(match[2])
            if end > len(adif):
                raise ValueError("Truncated ADIF field")
            current[field] = adif[pos:end].strip().upper()
            pos = end
        else:
            raise ValueError("Unexpected ADIF tag")
    if current:
        raise ValueError("Unterminated ADIF record")


def synchronize(url, key, extra=(), request=fetch, excluded=()):
    base = url.rstrip("/") + "/api/"
    rows = request(base + "station_info/" + quote(key, safe=""))
    if not isinstance(rows, list) or not rows:
        raise ValueError("No visible Wavelog station locations")
    stations = {int(r["station_id"]): str(r["station_profile_name"]) for r in rows}
    for sid in extra:
        stations.setdefault(sid, "Additional location")
    for sid in excluded:
        stations.pop(sid, None)
    if not stations:
        raise ValueError("No visible station remains in the selected award scope")
    awards = {}
    total = 0
    for sid in stations:
        cursor = 0
        while True:
            p = request(
                base + "get_contacts_adif",
                dict(key=key, station_id=sid, fetchfromid=cursor, limit=1000),
            )
            if p.get("status") != "successful":
                raise ValueError("Wavelog export did not report success")
            count = p["exported_qsos"]
            next_id = int(p["lastfetchedid"])
            if type(count) is not int or count < 0:
                raise ValueError("Invalid export count")
            if count == 0:
                if p["adif"] is not None or next_id != cursor:
                    raise ValueError("Invalid empty export")
                break
            if next_id <= cursor:
                raise ValueError("Export cursor stalled")
            seen = 0
            for q in records(p["adif"]):
                seen += 1
                if q.get("SWL") == "Y" or q.get("QSO_COMPLETE") in {"N", "NIL"}:
                    continue
                if not q.get("DXCC", "").isdigit():
                    raise ValueError(
                        "QSO lacks a numeric DXCC. Review Wavelog before classifying ATNO."
                    )
                entity = str(int(q["DXCC"]))
                if entity == "0":
                    continue
                entry = awards.setdefault(
                    entity, dict(confirmed=False, digital=False, bands=set())
                )
                if any(q.get(k) in {"Y", "V"} for k in ("LOTW_QSL_RCVD", "QSL_RCVD")):
                    entry["confirmed"] = True
                    entry["bands"].add(q.get("BAND", "").lower())
                    if {q.get("MODE"), q.get("SUBMODE")} & DIGITAL:
                        entry["digital"] = True
            if seen != count:
                raise ValueError("QSO count differs from export")
            total += count
            cursor = next_id
    for entry in awards.values():
        entry["bands"] = sorted(entry["bands"])
    return dict(awards=awards, stations=stations, qsos=total)
