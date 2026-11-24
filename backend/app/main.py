"""Meenoe API. Run with: uvicorn app.main:app --reload --port 8000"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import cards, decisions, ledger, mandates, meenoes, system, users, ws
from .config import get_settings
from .db import init_db
from .events import hub
from .orchestrator.authority import AuthorityError
from .runtime import build_runtime, get_runtime, set_runtime
from .services.errors import Blocked, ServiceError

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio

    init_db()
    try:
        get_runtime()
        owns_runtime = False
    except RuntimeError:
        set_runtime(build_runtime())
        owns_runtime = True
    rt = get_runtime()
    hub.bind(asyncio.get_running_loop())
    await rt.orchestrator.recover()
    rt.orchestrator.start()
    try:
        yield
    finally:
        await rt.orchestrator.stop()
        if owns_runtime:
            set_runtime(None)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Meenoe", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(ServiceError)
    async def _service_error(_: Request, e: ServiceError):
        body: dict = {"detail": e.message}
        if isinstance(e, Blocked):
            body["violations"] = [v.model_dump() for v in e.violations]
        return JSONResponse(body, status_code=e.status)

    @app.exception_handler(AuthorityError)
    async def _authority_error(_: Request, e: AuthorityError):
        return JSONResponse({"detail": e.reason, "action": e.action}, status_code=403)

    for r in (system.router, users.router, meenoes.router, mandates.router, decisions.router, cards.router,
              ledger.router, ws.router):
        app.include_router(r)
    return app


app = create_app()
