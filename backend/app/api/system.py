from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from .. import metrics
from ..config import get_settings
from ..db import check_db
from ..runtime import Runtime
from ..services.errors import Forbidden
from ..util import same
from .deps import Auth, auth_context, runtime

router = APIRouter(tags=["system"])


@router.get("/health")
@router.get("/health/live")
@router.get("/api/health")
def health():
    """Liveness: the process is up. Does not touch dependencies."""
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request):
    """Readiness: the database (and Redis, when configured) answer. Load balancers route only to ready pods."""
    checks: dict[str, str] = {}
    try:
        await asyncio.wait_for(asyncio.to_thread(check_db), timeout=3)
        checks["database"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["database"] = f"error: {type(e).__name__}"
    limiter = getattr(request.app.state, "limiter", None)
    if get_settings().redis_url and limiter is not None and limiter._redis is not None:  # noqa: SLF001
        try:
            await asyncio.wait_for(limiter._redis.ping(), timeout=2)  # noqa: SLF001
            checks["redis"] = "ok"
        except Exception as e:  # noqa: BLE001
            checks["redis"] = f"error: {type(e).__name__}"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ok" if ok else "unavailable", "checks": checks}, status_code=200 if ok else 503)


@router.get("/metrics", include_in_schema=False)
def prometheus(request: Request):
    st = get_settings()
    if st.metrics_token:
        header = request.headers.get("authorization", "")
        if not same(header.removeprefix("Bearer ").strip(), st.metrics_token):
            raise Forbidden("Metrics token required")
    elif st.env == "production":
        raise Forbidden("Set METRICS_TOKEN to expose metrics")
    return Response(metrics.render(), media_type="text/plain; version=0.0.4")


@router.get("/api/system")
async def system(rt: Runtime = Depends(runtime), auth: Auth = Depends(auth_context)):
    out = {"llm": rt.llm.describe(), "step_delay_seconds": rt.settings.step_delay_seconds,
           "version": rt.settings.version, "env": rt.settings.env}
    pool = getattr(rt.stations, "pool", None)
    problem = pool.engine.problem() if pool is not None else None
    out["agents"] = {"engine": "harness" if pool is not None and problem is None else "stations",
                     "configured": rt.settings.agent_engine, **({"detail": problem} if problem else {})}
    if auth.is_admin:
        out["bus"] = await rt.bus.status()
    else:
        out["bus"] = {"bus": (await rt.bus.status()).get("bus"), "connected": True, "detail": ""}
        out["llm"] = {"provider": out["llm"].get("provider"), "model": out["llm"].get("model")}
    return out
