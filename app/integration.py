"""Read-only station display API. Shares filtering with the dashboard, omits odds."""

import asyncio
import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

FIELDS = ("call", "entity", "dxcc", "khz", "band", "mode", "spotter",
          "source", "snr", "distance", "age")


async def opportunities(service, limit):
    view = await service.views.get(service)
    return dict(
        spots=[{k: row.get(k) for k in FIELDS} for row in view.visible[:limit]],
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

    return router
