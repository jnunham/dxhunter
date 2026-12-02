"""Logbooks other than Wavelog: an ADIF file from any logging program, ARRL
Logbook of the World, and QSOs WSJT-X reports as you log them.

Every source ends up as the same award summary Wavelog produces:
    {entity: {"confirmed": bool, "digital": bool, "bands": [confirmed bands]}}
An entity is "worked" when it appears at all.
"""

import re
import time
import urllib.parse
import urllib.request

from . import modes
from .core import DIGITAL, band_of

# ---- ADIF ---------------------------------------------------------------------
# Lenient reader for files written by any logger: tags are case-insensitive,
# anything between fields (comments, line breaks) is skipped, and lengths
# count bytes, so the text is read as Latin-1 (one byte = one character).
_TAG = re.compile(rb"<([A-Za-z0-9_]+)(?::(\d+)(?::[A-Za-z])?)?>")


def adif_records(data):
    if isinstance(data, str):
        data = data.encode("latin-1", "replace")
    pos = 0
    head = re.search(rb"<eoh>", data, re.I)
    if head:
        pos = head.end()
    current = {}
    while True:
        m = _TAG.search(data, pos)
        if not m:
            break
        name = m[1].decode().upper()
        pos = m.end()
        if name == "EOR":
            if current.get("CALL"):
                yield current
            current = {}
        elif m[2] is not None:
            end = pos + int(m[2])
            current[name] = data[pos:end].decode("latin-1").strip().upper()
            pos = end
    # A last record without <EOR> is ignored, as the ADIF spec requires.


def header_field(data, name):
    """A field from the ADIF header (before <EOH>), or ''."""
    head = re.search(rb"<eoh>", data, re.I)
    if not head:
        return ""
    for m in _TAG.finditer(data, 0, head.start()):
        if m[1].decode().upper() == name and m[2] is not None:
            return data[m.end() : m.end() + int(m[2])].decode("latin-1").strip()
    return ""


def qso(record, catalog, overrides):
    """One award-relevant QSO from an ADIF record, or None to skip it."""
    if record.get("SWL") == "Y" or record.get("QSO_COMPLETE") in {"N", "NIL"}:
        return None
    call = record.get("CALL", "")
    dxcc = record.get("DXCC", "")
    if dxcc.isdigit():
        entity = int(dxcc)
    else:
        # LoTW leaves DXCC out of unconfirmed QSOs, and some loggers never
        # write it: work it out from the callsign (current prefixes).
        entity = overrides.get(call) or catalog.resolve(call)
    if not entity:
        return None
    band = record.get("BAND", "").lower()
    if not band and record.get("FREQ", "").replace(".", "", 1).isdigit():
        band = band_of(float(record["FREQ"]) * 1000).lower()
    mode, sub = record.get("MODE", ""), record.get("SUBMODE", "")
    confirmed = any(record.get(k) in {"Y", "V"} for k in ("LOTW_QSL_RCVD", "QSL_RCVD"))
    return dict(
        call=call,
        entity=str(entity),
        band=band if band != "unknown" else "",
        mode=modes.from_adif(mode, sub),
        digital=bool({mode, sub} & DIGITAL) or modes.from_adif(mode, sub) in modes.DIGITAL,
        confirmed=confirmed,
        date=record.get("QSO_DATE", ""),
    )


def summarize(qsos):
    awards = {}
    for q in qsos:
        entry = awards.setdefault(q["entity"], dict(confirmed=False, digital=False, bands=set()))
        if q["confirmed"]:
            entry["confirmed"] = True
            if q["band"]:
                entry["bands"].add(q["band"])
            if q["digital"]:
                entry["digital"] = True
    for entry in awards.values():
        entry["bands"] = sorted(entry["bands"])
    return awards


def from_adif(data, catalog, overrides):
    """Award summary from an ADIF file's bytes. Raises ValueError if it isn't one."""
    qsos, skipped, seen = [], 0, 0
    for record in adif_records(data):
        seen += 1
        q = qso(record, catalog, overrides)
        if q:
            qsos.append(q)
        else:
            skipped += 1
    if not seen:
        raise ValueError("No QSOs found: is this an ADIF (.adi) file?")
    return dict(awards=summarize(qsos), qsos=len(qsos), skipped=skipped, stations={})


# ---- LoTW -----------------------------------------------------------------------
LOTW = "https://lotw.arrl.org/lotwuser/lotwreport.adi"


def lotw_fetch(user, password, extra=None, timeout=180):
    """Your LoTW QSOs as ADIF bytes. LoTW answers a refused login (or any
    failure) with an HTML page instead of ADIF, recognisable by the missing
    end-of-header tag."""
    query = dict(login=user, password=password, qso_query="1", qso_qsl="no", qso_qsldetail="yes")
    query.update(extra or {})
    req = urllib.request.Request(
        LOTW + "?" + urllib.parse.urlencode(query), headers={"User-Agent": "DX Hunter"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(200_000_001)
    if len(data) > 200_000_000:
        raise ValueError("LoTW download too large")
    if not re.search(rb"<eoh>", data, re.I):
        raise ValueError("LoTW refused the request: check the username and password")
    return data


def lotw_test(user, password):
    """Checks the login with a query that returns (almost) nothing."""
    today = time.strftime("%Y-%m-%d", time.gmtime())
    data = lotw_fetch(user, password, dict(qso_startdate=today), timeout=60)
    return int(header_field(data, "APP_LOTW_NUMREC") or 0)


def lotw_synchronize(user, password, catalog, overrides, fetch=lotw_fetch):
    data = fetch(user, password)
    result = from_adif(data, catalog, overrides) if re.search(rb"<eor>", data, re.I) else dict(
        awards={}, qsos=0, skipped=0, stations={}
    )
    return result


# ---- QSOs logged in WSJT-X ------------------------------------------------------
LIVE_DAYS = 45  # kept until the logbook surely includes them


def merge(base, live, now=None):
    """The logbook summary plus QSOs WSJT-X reported since (worked, not
    confirmed). Returns a new snapshot; base may be None (no logbook yet)."""
    now = now or time.time()
    fresh = [q for q in live if now - q["time"] < LIVE_DAYS * 86400]
    if base is None and not fresh:
        return None
    out = dict(base or dict(awards={}, qsos=0, stations={}))
    awards = {k: dict(v) for k, v in out["awards"].items()}
    added = 0
    for q in fresh:
        if q["entity"] not in awards:
            added += 1
            awards[q["entity"]] = dict(confirmed=False, digital=False, bands=[])
    out.update(awards=awards, live=len(fresh), live_new=added)
    out.setdefault("time", None)
    return out
