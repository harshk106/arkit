"""Web dashboard backend: streams the same scenario generators `arkit.demo` prints, as SSE.

No business logic lives here — every endpoint just wraps a generator from `arkit.scenarios`.
"""
from __future__ import annotations

import json

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from ..scenarios import SCENARIOS

app = FastAPI(title="arkit dashboard")


async def _sse(gen):
    async for event in gen:
        yield f"data: {json.dumps(event)}\n\n"


@app.get("/api/{name}/stream")
def stream(name: str):
    if name not in SCENARIOS:
        raise HTTPException(404, f"unknown scenario '{name}'; choose one of {sorted(SCENARIOS)}")
    return StreamingResponse(_sse(SCENARIOS[name]()), media_type="text/event-stream",
                              headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
