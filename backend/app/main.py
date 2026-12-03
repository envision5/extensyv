"""Extensyv API. Run with: uvicorn app.main:app --reload --port 8000"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import metrics
from .api import admin, auth, cards, decisions, ledger, mandates, extensyvs, scim, system, users, ws
from .api import flows_api, formats_api, integrations_api, knowledge_api, notifications_api, people_api, prep_api, reserved_api, setup_api
from .api import ai_settings_api, followups_api, inquiry_api, measure_api
from . import flows, pings  # noqa: F401  (subscribe flows and pings to domain events)
from .config import get_settings
from .db import init_db
from .events import hub
from .orchestrator.authority import AuthorityError
from .runtime import build_runtime, get_runtime, set_runtime
from .security import RateLimiter, SecurityMiddleware, configure_logging
from .services.errors import Blocked, ServiceError

log = logging.getLogger("extensyv")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db()
    try:
        get_runtime()
        owns_runtime = False
    except RuntimeError:
        set_runtime(build_runtime())
        owns_runtime = True
    rt = get_runtime()
    hub.bind(asyncio.get_running_loop())
    await hub.start(settings.redis_url)
    await rt.orchestrator.recover()
    rt.orchestrator.start()
    # The advocate agents' tool server (/mcp). If the `mcp` package is missing the API must still serve the web app:
    # /mcp then answers 503 (see Dispatcher) and this log line says why, instead of the whole API crash-looping.
    app.state.mcp_app, mcp_running = None, None
    try:
        from .agents.mcp_tools import build_app
        app.state.mcp_app, mcp_manager = build_app()  # one per start
        mcp_running = mcp_manager.run()
        await mcp_running.__aenter__()
    except ModuleNotFoundError as exc:
        log.error("agent tool server disabled, /mcp will answer 503: %s", exc)
    log.info("extensyv started env=%s worker=%s sso=%s", settings.env, settings.run_worker, rt.oidc.enabled)
    try:
        yield
    finally:
        if mcp_running is not None:
            await mcp_running.__aexit__(None, None, None)
        await rt.orchestrator.stop()
        await hub.stop()
        await app.state.limiter.close()
        if owns_runtime:
            set_runtime(None)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(json_logs=settings.env == "production")
    docs = settings.show_docs
    app = FastAPI(title="Extensyv", version=settings.version, lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url=None, openapi_url="/openapi.json" if docs else None)
    app.state.limiter = RateLimiter(settings.redis_url)
    if settings.cors_list:  # only for a SPA on another origin; the default deployment is same-origin
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=True,
                           allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                           allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID"])
    app.add_middleware(SecurityMiddleware, max_body=settings.max_body_bytes, hsts=settings.secure_cookies,
                       limiter=app.state.limiter, api_limit=settings.rate_limit_api_per_minute,
                       metrics=metrics.http_metrics, upload_max=settings.knowledge_max_bytes)

    @app.exception_handler(ServiceError)
    async def _service_error(_: Request, e: ServiceError):
        body: dict = {"detail": e.message}
        if isinstance(e, Blocked):
            body["violations"] = [v.model_dump() for v in e.violations]
        return JSONResponse(body, status_code=e.status)

    @app.exception_handler(AuthorityError)
    async def _authority_error(_: Request, e: AuthorityError):
        return JSONResponse({"detail": e.reason, "action": e.action}, status_code=403)

    @app.exception_handler(scim.ScimError)
    async def _scim_error(_: Request, e: scim.ScimError):
        return scim.scim_error_response(e)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, e: RequestValidationError):
        if request.url.path.startswith("/scim"):
            return scim.scim_error_response(scim.ScimError(400, "Invalid request", "invalidSyntax"))
        return JSONResponse({"detail": e.errors()}, status_code=422)

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, e: Exception):  # never leak stack traces to clients
        log.exception("unhandled error")
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    from .agents.mcp_tools import Dispatcher
    app.mount("/mcp", Dispatcher(lambda: getattr(app.state, "mcp_app", None)))

    for r in (system.router, auth.router, users.router, admin.router, scim.router, extensyvs.router, mandates.router,
              decisions.router, cards.router, ledger.router, ws.router, formats_api.router, integrations_api.router,
              knowledge_api.router, people_api.router, reserved_api.router, flows_api.router, notifications_api.router, prep_api.router, prep_api.speech_router,
              setup_api.router, measure_api.router, ai_settings_api.router, ai_settings_api.members_router,
              followups_api.router, inquiry_api.router):
        app.include_router(r)
    return app


app = create_app()
