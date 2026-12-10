"""DXpedition list from DX Needed (wavelog-dx-checker).

DX Needed reads the weekly ARRL DX Bulletin and serves the stations in it
(call, DXCC entity, activity dates, need) at /api/dxpeditions, behind a
read-only key. DX Hunter reads that list every few hours and tags spots of
those stations as DXpeditions: they sort to the top and are never hidden
just because their mode had to be guessed from the frequency (DXpeditions
often run Fox/Hound away from the usual FT8 frequencies).
"""

import datetime as dt
import json
import re
import urllib.error
import urllib.parse
import urllib.request

# Suffixes that don't change who or where a station is: W1AW/P is W1AW.
_PLAIN = re.compile(r"/(?:P|M|QRP|QRPP|A|B|J|LH|\d)$")
MAX_BYTES = 2_000_000


def norm(call):
    call = (call or "").strip().upper()
    while _PLAIN.search(call):
        call = _PLAIN.sub("", call)
    return call


def active(payload, today=None):
    """{normalized call: station} for stations on the air around today
    (a day's slack either side; no dates counts as on the air)."""
    today = today or dt.date.today()
    out = {}
    for st in (payload or {}).get("stations", []):
        try:
            start = dt.date.fromisoformat(st["start"]) if st.get("start") else None
            end = dt.date.fromisoformat(st["end"]) if st.get("end") else None
        except (TypeError, ValueError):
            start = end = None
        if start and today < start - dt.timedelta(days=1):
            continue
        if end and today > end + dt.timedelta(days=1):
            continue
        call = norm(st.get("call"))
        if call:
            out[call] = dict(
                call=st.get("call"), dxcc=st.get("dxcc"), start=st.get("start"), end=st.get("end"),
                kind=st.get("kind"), bulletin=(payload or {}).get("bulletin"),
            )
    return out


def lookup(table, call):
    """The DXpedition entry for a spotted call, or None."""
    return table.get(norm(call)) if table else None


def check_url(url):
    p = urllib.parse.urlparse(url or "")
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ValueError("Enter the full address from DX Needed, starting with http:// or https://")
    return url


def fetch(url, key):
    """Read the list. Raises RuntimeError with a plain-language reason."""
    req = urllib.request.Request(
        check_url(url), headers={"Authorization": "Bearer " + key, "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise RuntimeError("DX Needed refused the key: copy it again from its Settings") from e
        if e.code == 404:
            raise RuntimeError("Not found: update DX Needed, and check the address") from e
        if e.code == 429:
            raise RuntimeError("DX Needed is pausing after wrong keys: try again in a few minutes") from e
        raise RuntimeError(f"DX Needed answered {e.code}") from e
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError("Couldn't reach DX Needed: " + str(getattr(e, "reason", e))) from e
    if len(body) > MAX_BYTES:
        raise RuntimeError("The list is too large")
    try:
        data = json.loads(body)
    except ValueError as e:
        raise RuntimeError("That address didn't return a DXpedition list") from e
    if not isinstance(data, dict) or not isinstance(data.get("stations"), list):
        raise RuntimeError("That address didn't return a DXpedition list")
    return data
