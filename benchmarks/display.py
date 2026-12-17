"""Run python -m benchmarks.display [path-to-qthclock] for a local integration check."""

import asyncio
import json
import secrets
import socket
import sys
import tempfile
import time
from pathlib import Path

import httpx
import uvicorn

from app.main import app
from app.service import Service


def report(i, now):
    return dict(call=f"JA{i % 500}XYZ", source="RBN", spotter=f"S{i % 100}",
                grid=f"EN{i % 100:02}", time=now, khz=14074, mode="FT8", snr=-12)


async def check(root, url, password, svc):
    async with httpx.AsyncClient(base_url=url, auth=("admin", password), trust_env=False) as client:
        path = "/api/v1/opportunities"
        for rate in (0, 10, 50, 200):
            # Simulate three seconds between refreshes without sleeping.
            now = time.time()
            for i in range(rate * 3):
                svc.add(report(i, now))
            svc.views.current = None
            start = time.perf_counter()
            displays = await asyncio.gather(*(client.get(path) for _ in range(5)))
            elapsed = 1000 * (time.perf_counter() - start)
            full = (await client.get("/api/dashboard")).raise_for_status()
            dashboard = full.json()
            assert len(dashboard["spots"]) == 250
            for response in displays:
                data = response.raise_for_status().json()
                assert data["visible"] == dashboard["visible"]
                assert len(data["spots"]) == 12
                for item, original in zip(data["spots"], dashboard["spots"]):
                    assert item == {key: original[key] for key in item}
                    assert "chance" not in item
            print(f"{rate} spots/s, 5 displays {elapsed:.1f} ms, "
                  f"{len(displays[0].content)} vs {len(full.content)} bytes")
        async with client.stream("GET", path + "/stream?limit=1") as stream:
            line = await anext(stream.raise_for_status().aiter_lines())
            assert line.startswith("data: ") and len(json.loads(line[6:])["spots"]) == 1
        if len(sys.argv) > 1:
            config = root / "config.json"
            config.write_text(json.dumps(dict(dxhunter=dict(
                enabled=True, url=url, username="admin", password=password, maxSpots=2
            ))))
            proc = await asyncio.create_subprocess_exec(
                sys.argv[1], "-config", str(config), "-check-dxhunter",
                stdout=asyncio.subprocess.PIPE,
            )
            output, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
            assert proc.returncode == 0 and output.count(b"via RBN") == 2, output
            print("QTHClock read two opportunities")


async def main():
    with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
        root = Path(folder)
        password = secrets.token_hex(16)
        (root / "admin.password").write_text(password)
        svc = app.state.svc = Service(root, root)
        svc.filters["profile"] = "All spots"
        svc.cfg["grid"] = "EN72"
        now = time.time()
        for i in range(12000):
            svc.add(report(i, now - (12000 - i) / 50))
        # Disable lifespan so no real cluster, logbook or UDP jobs start.
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Test server did not start")
                await asyncio.sleep(0.01)
            await check(root, url, password, svc)
        finally:
            server.should_exit = True
            await task
            await svc.stop()


if __name__ == "__main__":
    asyncio.run(main())
