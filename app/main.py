import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles

from .config import Filters, Preset, StationUpdate
from .core import BANDS, PROFILES, SOURCES
from .service import ASSETS, Service


@asynccontextmanager
async def lifespan(app):
    svc = Service(
        Path(os.environ.get("DXH_DATA", "/data")),
        Path(os.environ.get("DXH_SECRETS", "/run/dxhunter")),
    )
    app.state.svc = svc
    svc.start()
    try:
        yield
    finally:
        await svc.stop()


app = FastAPI(
    title="DX Hunter",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
basic = HTTPBasic()


def admin(request: Request, c: HTTPBasicCredentials = Depends(basic)):
    s = request.app.state.svc
    if c.username != "admin" or not secrets.compare_digest(
        c.password.encode(), s.password.encode()
    ):
        raise HTTPException(
            401,
            "Station login required",
            headers={"WWW-Authenticate": 'Basic realm="DX Hunter"'},
        )
    return s


@app.middleware("http")
async def protect(request, call_next):
    if (
        request.method not in {"GET", "HEAD"}
        and request.headers.get("X-DX-Hunter") != "1"
    ):
        return JSONResponse({"detail": "Missing same-origin request header"}, 403)
    response = await call_next(request)
    response.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        }
    )
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse(
        {
            "detail": "Invalid input. "
            + ", ".join(".".join(map(str, e["loc"])) for e in exc.errors())
        },
        422,
    )


@app.get("/healthz")
async def health(request: Request):
    s = request.app.state.svc
    s.db.db.execute("SELECT 1")
    if any(t.done() for t in s.jobs):
        raise HTTPException(503, "Worker exited")
    return {"status": "ok"}


@app.get("/")
async def home(s=Depends(admin)):
    return FileResponse(ASSETS / "static" / "index.html")


app.mount("/assets", StaticFiles(directory=ASSETS / "static"), name="assets")


@app.get("/api/settings")
async def settings(s=Depends(admin)):
    return dict(
        station=s.cfg,
        filters=s.filters,
        profiles=s.presets,
        has_key=bool(s.db.get("credential")),
        bands=list(BANDS),
        sources=SOURCES,
        hunts=PROFILES,
        entities=s.catalog.names,
    )


@app.put("/api/station")
async def station(body: StationUpdate, s=Depends(admin)):
    cfg = body.station.model_dump()
    if any(v not in s.catalog.names for v in cfg["overrides"].values()):
        raise HTTPException(422, "Unknown current DXCC entity")
    if cfg["url"] != s.cfg["url"] and not body.key:
        raise HTTPException(422, "Enter the key for the new Wavelog URL")
    scope_changed = any(
        cfg[k] != s.cfg.get(k, []) for k in ("url", "extra", "excluded", "call")
    )
    changed = body.key or scope_changed
    updates = {"station": cfg}
    if body.key:
        updates["credential"] = s.cipher.encrypt(body.key.encode()).decode()
    if scope_changed:
        updates.update(snapshot=None, sync_state="Awaiting sync")
    s.db.put(**updates)
    s.cfg = cfg
    if changed:
        if scope_changed:
            s.snapshot = None
        s.sync_state = "Awaiting sync"
        s.trigger.set()
    s.cache = None
    return {"saved": True}


@app.put("/api/filters")
async def filters(body: Filters, s=Depends(admin)):
    value = body.model_dump()
    s.db.put(filters=value)
    s.filters = value
    s.cache = None
    return {"saved": True}


@app.post("/api/profiles")
async def profile(body: Preset, s=Depends(admin)):
    profiles = {**s.presets, body.name: body.filters.model_dump()}
    s.db.put(profiles=profiles)
    s.presets = profiles
    return {"saved": True}


@app.post("/api/sync")
async def sync(s=Depends(admin)):
    if not s.db.get("credential"):
        raise HTTPException(409, "Enter your Wavelog read key in Station settings")
    if not s.busy:
        s.trigger.set()
    return {"queued": True}


@app.get("/api/dashboard")
async def dashboard(s=Depends(admin)):
    visible, counts, _ = s.view()
    snap = s.snapshot
    stats = None
    if snap:
        active = {
            int(k): a for k, a in snap["awards"].items() if int(k) in s.catalog.names
        }
        confirmed = sum(a["confirmed"] for a in active.values())
        stats = dict(
            worked=len(active),
            confirmed=confirmed,
            unconfirmed=len(active) - confirmed,
            atno=len(s.catalog.names) - len(active),
        )
    return dict(
        spots=visible[:250],
        visible=len(visible),
        stats=stats,
        counts=counts,
        retained=len(s.spots),
        dropped=s.drops,
        sources={
            k: {
                "state": v if k in s.cfg["feeds"] else "Disabled",
                "last": s.last.get(k),
            }
            for k, v in s.sources.items()
        },
        references=s.refs,
        sync=s.sync_state,
        last_sync=snap and snap["time"],
        stations=snap and snap["stations"],
        qsos=snap and snap["qsos"],
        profile=s.filters["profile"],
        call=s.cfg["call"],
    )


@app.get("/api/inspect")
async def inspect(q: str = "", offset: int = 0, s=Depends(admin)):
    rows = s.view()[2]
    query = q.strip().upper()
    rows = [
        r for r in rows if not query or query in (r["call"], r["spotter"], str(r["id"]))
    ]
    offset = max(0, offset)
    return dict(total=len(rows), rows=rows[offset : offset + 100], raw=list(s.raw))
