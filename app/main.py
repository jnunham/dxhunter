import asyncio
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles

from . import geo, updates, wavelog
from .config import Filters, Preset, Setup, Station, StationUpdate, WavelogTest
from .core import BANDS, PROFILES, SOURCES, center, distance
from .feeds import CLUSTERS
from .service import ASSETS, Service, log as log_event


def log_failure(event, exc, secret="", **fields):
    detail = (type(exc).__name__ + ": " + str(exc))[:500]
    if secret:
        detail = detail.replace(secret, "***")
        fields = {k: str(v).replace(secret, "***") for k, v in fields.items()}
    log_event(event + "_error", error=detail, **fields)


@asynccontextmanager
async def lifespan(app):
    svc = Service(
        Path(os.environ.get("DXH_DATA", "/data")),
        Path(os.environ.get("DXH_SECRETS", "/run/dxhunter")),
    )
    app.state.svc = svc
    app.state.setup_lock = asyncio.Lock()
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
basic = HTTPBasic(auto_error=False)
CHALLENGE = {"WWW-Authenticate": 'Basic realm="DX Hunter"'}
# Brute-force guard: after 5 wrong logins from one address, it waits a
# minute (doubling, up to an hour) before another try is even checked.
FAILS = {}


def login_ok(request, s, c):
    ip = request.client.host if request.client else "?"
    count, until = FAILS.get(ip, (0, 0))
    if until > time.time():
        raise HTTPException(429, "Too many wrong logins · try again later")
    if c and s.check_login(c.username, c.password):
        FAILS.pop(ip, None)
        return True
    if c:
        count += 1
        if len(FAILS) > 1000:
            FAILS.clear()
        FAILS[ip] = (
            count,
            time.time() + min(3600, 60 * 2 ** (count - 5)) if count >= 5 else 0,
        )
    return False


async def admin(request: Request, c: HTTPBasicCredentials | None = Depends(basic)):
    s = request.app.state.svc
    if not s.has_login:
        raise HTTPException(409, "Setup required · open /setup")
    if not login_ok(request, s, c):
        raise HTTPException(401, "Station login required", headers=CHALLENGE)
    return s


async def setup_access(
    request: Request, c: HTTPBasicCredentials | None = Depends(basic)
):
    """Open until the first login exists, then the normal login applies."""
    s = request.app.state.svc
    if s.has_login and not login_ok(request, s, c):
        raise HTTPException(401, "Station login required", headers=CHALLENGE)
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
            "X-Frame-Options": "DENY",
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


@app.exception_handler(Exception)
async def crashed(request, exc):
    log_failure("request", exc, path=request.url.path)
    return JSONResponse(
        {"detail": "Internal error (" + type(exc).__name__ + ") · see container logs"},
        500,
    )


@app.get("/healthz")
async def health(request: Request):
    s = request.app.state.svc
    s.db.db.execute("SELECT 1")
    if any(t.done() for t in s.jobs):
        raise HTTPException(503, "Worker exited")
    return {"status": "ok"}


@app.get("/")
async def home(request: Request, c: HTTPBasicCredentials | None = Depends(basic)):
    s = request.app.state.svc
    if not s.has_login:
        return FileResponse(ASSETS / "static" / "setup.html")
    await admin(request, c)
    if not s.configured:
        return RedirectResponse("/setup", 303)
    return FileResponse(ASSETS / "static" / "index.html")


@app.get("/setup")
async def setup_page(s=Depends(setup_access)):
    return FileResponse(ASSETS / "static" / "setup.html")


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
        regions=geo.available(),
    )


def apply_station(s, cfg, key):
    if any(v not in s.catalog.names for v in cfg["overrides"].values()):
        raise HTTPException(422, "Unknown current DXCC entity")
    if cfg["url"] and cfg["url"] != s.cfg["url"] and not key:
        raise HTTPException(422, "Enter the key for the new Wavelog URL")
    scope_changed = any(
        cfg[k] != s.cfg.get(k, []) for k in ("url", "extra", "excluded", "call")
    )
    changed = key or scope_changed
    updates = {"station": cfg}
    if key:
        updates["credential"] = s.cipher.encrypt(key.encode()).decode()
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


@app.put("/api/station")
async def station(body: StationUpdate, s=Depends(admin)):
    apply_station(s, body.station.model_dump(), body.key)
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


# ---- in-app updates (relayed to the updater container) ----------------------


@app.get("/api/update/status")
async def update_status(s=Depends(admin)):
    return await asyncio.to_thread(updates.call, "GET", "/status")


@app.post("/api/update/check")
async def update_check(s=Depends(admin)):
    return await asyncio.to_thread(updates.call, "POST", "/check", 150)


@app.post("/api/update/start")
async def update_start(s=Depends(admin)):
    return await asyncio.to_thread(updates.call, "POST", "/update")


@app.get("/api/inspect")
async def inspect(q: str = "", offset: int = 0, s=Depends(admin)):
    rows = s.view()[2]
    query = q.strip().upper()
    rows = [
        r for r in rows if not query or query in (r["call"], r["spotter"], str(r["id"]))
    ]
    offset = max(0, offset)
    return dict(total=len(rows), rows=rows[offset : offset + 100], raw=list(s.raw))


# ---- first-launch setup wizard ----------------------------------------------


@app.get("/api/setup/state")
async def setup_state(s=Depends(setup_access)):
    seen = []
    for r in s.raw:
        if r["source"] == "WSJT-X" and r["reason"] == "Unconfigured sender IP":
            if r["sample"] not in seen:
                seen.append(r["sample"])
    return dict(
        needs_account=not s.has_login,
        configured=s.configured,
        username=(s.auth or {}).get("username", "admin"),
        station=s.cfg,
        filters=s.filters,
        has_key=bool(s.db.get("credential")),
        clusters=CLUSTERS,
        bands=list(BANDS),
        sources=SOURCES,
        hunts=PROFILES,
        wsjt_senders=seen,
        wsjt_state=s.sources.get("WSJT-X"),
        tls=os.environ.get("DXH_TLS", "on") != "off",
        network=os.environ.get("DXH_NETWORK", "bridge"),
        recent_senders=sorted(
            s.wsjt_senders, key=lambda ip: s.wsjt_senders[ip], reverse=True
        )[:5],
    )


@app.get("/api/setup/nodes")
async def setup_nodes(grid: str = "", limit: int = 30, s=Depends(setup_access)):
    home = center(grid.strip())
    if not home:
        raise HTTPException(422, "Enter a valid grid square first")
    rows = []
    for call, n in s.nodes.items():
        point = center(n.get("grid", ""))
        if point:
            rows.append(dict(call=call, **n, km=distance(home, point)))
    rows.sort(key=lambda r: r["km"])
    return dict(
        status=s.refs.get("nodes", "Loading"),
        total=len(s.nodes),
        nodes=rows[: max(1, min(limit, 100))],
    )


@app.post("/api/setup/wavelog")
async def setup_wavelog(body: WavelogTest, s=Depends(setup_access)):
    try:
        url = Station(url=body.url).url
    except ValueError:
        raise HTTPException(422, "Enter the Wavelog address, e.g. http://host:port")
    key = body.key.strip()
    if not key and s.db.get("credential") and url == s.cfg["url"]:
        key = s.cipher.decrypt(s.db.get("credential").encode()).decode()
    if not key:
        raise HTTPException(422, "Enter your Wavelog API key")
    candidates = [url]
    if not url.lower().endswith("index.php"):
        candidates.append(url + "/index.php")
    error = "No response"
    for base in candidates:
        try:
            rows = await asyncio.to_thread(
                wavelog.fetch, base + "/api/station_info/" + quote(key, safe="")
            )
        except HTTPError as exc:
            error = (
                "HTTP "
                + str(exc.code)
                + (" · check the API key" if exc.code in (401, 403) else "")
                + (
                    " · Wavelog redirected; use its exact base URL"
                    if 300 <= exc.code < 400
                    else ""
                )
            )
            continue
        except (URLError, OSError) as exc:
            error = "Cannot reach Wavelog · " + str(getattr(exc, "reason", exc))
            continue
        except ValueError:
            error = "That address did not return Wavelog API data (not JSON)"
            continue
        except Exception as exc:  # noqa: BLE001 - report, never crash the wizard
            error = "Unexpected reply from Wavelog · " + type(exc).__name__
            log_failure("wavelog_test", exc, key)
            continue
        try:
            stations = [
                dict(id=int(r["station_id"]), name=str(r["station_profile_name"]))
                for r in rows
            ]
        except (TypeError, KeyError, ValueError) as exc:
            error = "Wavelog answered, but not with a station list"
            log_failure("wavelog_test", exc, key, sample=str(rows)[:300])
            continue
        if stations:
            return dict(url=base, stations=stations)
        error = "Connected, but the key sees no station locations"
    log_event("wavelog_test_failed", reason=error)
    raise HTTPException(422, error)


@app.post("/api/setup")
async def setup_save(
    body: Setup,
    request: Request,
    c: HTTPBasicCredentials | None = Depends(basic),
    s=Depends(setup_access),
):
    async with request.app.state.setup_lock:
        # Someone else may have finished first-time setup while this form was open.
        if s.has_login and (not c or not s.check_login(c.username, c.password)):
            raise HTTPException(401, "Station login required", headers=CHALLENGE)
        if not s.has_login and not body.account:
            raise HTTPException(422, "Create a login to protect DX Hunter")
        apply_station(s, body.station.model_dump(), body.key.strip())
        value = body.filters.model_dump()
        s.filters = value
        s.db.put(filters=value, setup_complete=True)
        if body.account:
            s.set_login(body.account.username, body.account.password)
        s.cache = None
    return {"saved": True}
