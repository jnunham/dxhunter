"""Container entry point: prepare secrets, then serve the web app.

Environment (all optional, set in compose.yaml / .env):
  DXH_DATA        data directory (default /data)
  DXH_TLS         "on" (default, self-signed HTTPS) or "off" (plain HTTP,
                  e.g. behind a reverse proxy that terminates TLS)
  DXH_TLS_NAMES   extra hostnames/IPs for the generated certificate
  DXH_PORT        web port inside the container (default 8096)
  DXH_UDP_PORT    WSJT-X UDP port inside the container (default 2237)
"""

import json
import os
import time
from pathlib import Path

import uvicorn

from . import bootstrap

PORT = int(os.environ.get("DXH_PORT", "8096"))


def main():
    data = Path(os.environ.get("DXH_DATA", "/data"))
    legacy = Path(os.environ.get("DXH_SECRETS", "/run/dxhunter"))
    legacy = legacy if legacy.is_dir() else None
    tls = os.environ.get("DXH_TLS", "on").lower() not in {"off", "0", "false", "no"}
    options = {}
    if tls:
        key, crt = bootstrap.tls_files(data, legacy)
        options = dict(ssl_keyfile=str(key), ssl_certfile=str(crt))
        print(
            json.dumps(
                dict(
                    timestamp=time.time(),
                    event="tls_ready",
                    sha256=bootstrap.fingerprint(crt),
                )
            ),
            flush=True,
        )
    print(
        json.dumps(
            dict(
                timestamp=time.time(),
                event="listening",
                port=PORT,
                scheme="https" if tls else "http",
                hint="Open this port in a browser; the first visit starts setup.",
            )
        ),
        flush=True,
    )
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=PORT,
        workers=1,
        access_log=False,
        **options,
    )


if __name__ == "__main__":
    main()
