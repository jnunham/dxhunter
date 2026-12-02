"""Relay to the updater container (see updater/ and compose.yaml).

The updater has the Docker socket, so it's never exposed: DX Hunter talks to
it on the Compose network (or the host's loopback with host networking),
with a token the updater writes to a volume only these two containers share.
"""

import json
import os
import urllib.error
import urllib.request

URL = os.environ.get("DXH_UPDATER_URL", "").rstrip("/")
TOKEN_FILE = os.environ.get("DXH_UPDATER_TOKEN_FILE", "/run/updater/token")


def call(method, path, timeout=30):
    if not URL:
        return {"unavailable": True}
    try:
        with open(TOKEN_FILE, encoding="ascii") as f:
            token = f.read().strip()
    except OSError:
        return {"unavailable": True, "error": "updater token not found"}
    req = urllib.request.Request(
        URL + path,
        method=method,
        headers={"Authorization": "Bearer " + token},
        data=b"" if method == "POST" else None,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace").strip()[:300]
        return {"state": "failed", "error": detail or "updater answered HTTP " + str(exc.code)}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"unavailable": True, "error": "updater not reachable: " + str(getattr(exc, "reason", exc))}
