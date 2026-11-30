"""Docker HEALTHCHECK: exit 0 when /healthz answers."""

import os
import ssl
import sys
import urllib.request

tls = os.environ.get("DXH_TLS", "on").lower() not in {"off", "0", "false", "no"}
port = os.environ.get("DXH_PORT", "8096")
url = ("https" if tls else "http") + "://127.0.0.1:" + port + "/healthz"
try:
    urllib.request.urlopen(
        url, context=ssl._create_unverified_context() if tls else None, timeout=4
    ).read()
except Exception as exc:  # noqa: BLE001 - any failure means unhealthy
    print(exc)
    sys.exit(1)
