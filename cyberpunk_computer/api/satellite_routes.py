"""Satellite UI manifests + per-satellite history (docs/SATELLITES.md §8).

    GET /api/v1/satellites/manifests
        {"manifests": {"airmate@1": {...}, ...}, "errors": {file: [problem, ...]}}
        Every vendored manifest (satellites/manifests/*.v<n>.json); a node's
        manifest id is ``state.satellites.nodes[<id>].manifest``.
    GET /api/v1/satellites/{sat_id}/history?metric=t,sp&range=1h[&from=&to=&res=]
        {"sat_id", "manifest", "from", "to", "resolution",
         "series": {"t": [{"t", "min", "max", "avg", "last", "n"}, ...], ...}}
        The ``history: true`` metrics recorded as signals ``sat.<id>.<key>``
        (same tiers and point shape as /metrics). ``range`` is 15m/1h/6h/24h/
        7d/30d (default 1h) unless ``from`` is given; ``res`` as /metrics.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, HTTPException, Query

from ..satellite_manifests import KEY_RE, get_registry, signal_name
from .serialization import serialize_series

RANGES = {"15m": 900, "1h": 3600, "6h": 6 * 3600, "24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}
MAX_METRICS = 8


def register(app: FastAPI, prefix: str, require_auth, db, reads, bridge) -> None:
    @app.get(prefix + "/manifests", dependencies=[Depends(require_auth)])
    async def satellite_manifests() -> Dict[str, Any]:
        reg = get_registry()
        return {"manifests": reg.manifests, "errors": reg.errors}

    @app.get(prefix + "/{sat_id}/history", dependencies=[Depends(require_auth)])
    async def satellite_history(
        sat_id: int,
        metric: str = Query(..., description="comma-separated metric keys"),
        range_: Optional[str] = Query(None, alias="range", description="15m|1h|6h|24h|7d|30d"),
        from_: Optional[float] = Query(None, alias="from", description="unix start seconds"),
        to: Optional[float] = Query(None, description="unix end seconds"),
        res: Optional[str] = Query(None, description="auto|raw|1m|1h|1d"),
    ) -> Dict[str, Any]:
        if not 0 <= sat_id <= 99999:
            raise HTTPException(status_code=400, detail="sat_id out of range")
        keys = [k for k in (s.strip() for s in metric.split(",")) if k]
        if not keys or len(keys) > MAX_METRICS or not all(KEY_RE.match(k) for k in keys):
            raise HTTPException(status_code=400,
                                detail=f"metric: 1..{MAX_METRICS} comma-separated telemetry keys")
        end = to if to is not None else time.time()
        if from_ is not None:
            start = from_
        else:
            if range_ not in (None, "") and range_ not in RANGES:
                raise HTTPException(status_code=400, detail="range must be " + "|".join(RANGES))
            start = end - RANGES.get(range_ or "1h", 3600)
        if start >= end:
            raise HTTPException(status_code=400, detail="'from' must be before 'to'")
        resolution = None if res in (None, "", "auto") else res
        if resolution is not None and resolution not in ("raw", "1m", "1h", "1d"):
            raise HTTPException(status_code=400, detail="res must be auto|raw|1m|1h|1d")
        chosen = resolution or db.pick_resolution(start, end)

        def query() -> Dict[str, Any]:
            conn = reads.get()
            return {k: serialize_series(db.query_series(conn, signal_name(sat_id, k),
                                                        start, end, chosen))
                    for k in keys}

        series = await asyncio.to_thread(query)
        manifest = ""
        snap = bridge.latest_snapshot() if bridge is not None else None
        if snap:
            node = (snap.get("state", {}).get("satellites", {}).get("nodes", {})
                    .get(str(sat_id))) or {}
            manifest = node.get("manifest", "") or ""
        return {"sat_id": sat_id, "manifest": manifest, "from": start, "to": end,
                "resolution": chosen, "series": series}
