from __future__ import annotations

from fastapi import APIRouter, Depends

from ..runtime import Runtime
from .deps import runtime

router = APIRouter(tags=["system"])


@router.get("/health")
@router.get("/api/health")
def health():
    return {"status": "ok"}


@router.get("/api/system")
async def system(rt: Runtime = Depends(runtime)):
    return {"llm": rt.llm.describe(), "bus": await rt.bus.status(),
            "step_delay_seconds": rt.settings.step_delay_seconds, "version": "0.1.0"}