"""Read-only station display API. Shares filtering with the dashboard, omits odds."""

import asyncio
import json

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

FIELDS = ("call", "entity", "dxcc", "khz", "band", "mode", "spotter",
          "source", "snr", "distance", "age")


class Watchlist(BaseModel):
    rules: list[str] = Field(max_length=200)


def watched(row, rules):
    code = row.get("dxcc")
    return bool(rules.intersection((
        "call:" + row["call"], f"entity:{code}", f"band:{code}:{row['band']}",
        "mode:" + row["mode"],
    ))) or bool(row.get("dxped") and "expedition" in rules)


def display_row(row, rules):
    item = {k: row.get(k) for k in FIELDS}
    if watched(row, rules):
        item["watched"] = True
    return item


async def opportunities(service, limit):
    view = await service.views.get(service)
    rules = set(service.db.get("watches", []))
    return dict(
        spots=[display_row(row, rules) for row in view.visible[:limit]],
        visible=len(view.visible), profile=view.filters["profile"],
        stats=view.stats, sync=service.sync_state,
    )


async def events(service, limit):
    auth = service.auth
    while auth == service.auth:
        payload = await opportunities(service, limit)
        if auth != service.auth:
            return
        yield "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"
        await asyncio.sleep(3)


def integration_routes(admin):
    router = APIRouter(prefix="/api/v1/opportunities")
    size = Query(12, ge=1, le=250)

    @router.get("")
    async def current(limit: int = size, s=Depends(admin)):
        return await opportunities(s, limit)

    @router.get("/stream")
    async def stream(limit: int = size, s=Depends(admin)):
        return StreamingResponse(events(s, limit), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    @router.put("/watchlist")
    async def save(body: Watchlist, s=Depends(admin)):
        if any(not 0 < len(k) <= 80 for k in body.rules):
            raise HTTPException(422, "Invalid watch rule")
        s.db.put(watches=list(dict.fromkeys(body.rules)))
        return {"saved": True}

    return router
