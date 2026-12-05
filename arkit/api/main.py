"""Web dashboard backend: streams the same scenario generators `arkit.demo` prints, as SSE.

No business logic lives here — every endpoint just wraps a generator from `arkit.scenarios`.
When `frontend/dist` exists (built via `npm run build`, or baked in by the Dockerfile), it's also
served as static files at `/`, so the whole dashboard is one process on one origin in production —
no CORS or cross-service URL wiring needed. In local dev you still run `npm run dev` separately
(Vite's proxy handles `/api`), and that directory simply won't exist, so the mount is skipped.
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from ..scenarios import SCENARIOS

app = FastAPI(title="arkit dashboard")

# Defensive, not load-bearing: the production deploy is same-origin (see module docstring).
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])


async def _sse(gen):
    async for event in gen:
        yield f"data: {json.dumps(event)}\n\n"


@app.get("/api/{name}/stream")
def stream(name: str):
    if name not in SCENARIOS:
        raise HTTPException(404, f"unknown scenario '{name}'; choose one of {sorted(SCENARIOS)}")
    return StreamingResponse(_sse(SCENARIOS[name]()), media_type="text/event-stream",
                              headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _DIST.is_dir():
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="dashboard")
