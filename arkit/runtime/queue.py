from __future__ import annotations

import asyncio


async def run_many(factories, concurrency: int = 8):
    """Run zero-arg async factories with bounded concurrency; results keep input order."""
    sem = asyncio.Semaphore(concurrency)

    async def guarded(f):
        async with sem:
            return await f()

    return await asyncio.gather(*[guarded(f) for f in factories])
