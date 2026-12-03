"""Worker process: runs deliberations, the scheduler, retention and e-mail delivery. No HTTP.

    python -m app.worker

Run as many as you like; jobs and the scheduler are coordinated through database leases. API processes should run
with RUN_WORKER=false so that deliberation never competes with request handling.
"""
from __future__ import annotations

import asyncio
import logging
import signal

from .config import get_settings
from .db import init_db
from .events import hub
from .runtime import build_runtime, set_runtime
from .security import configure_logging

log = logging.getLogger("extensyv.worker")


async def main() -> None:
    settings = get_settings()
    configure_logging(json_logs=settings.env == "production")
    if not settings.run_worker:
        settings.run_worker = True  # this process exists to do the work
    init_db()
    rt = build_runtime(settings)
    set_runtime(rt)
    hub.bind(asyncio.get_running_loop())
    await hub.start(settings.redis_url)
    await rt.orchestrator.recover()
    rt.orchestrator.start()
    log.info("worker %s started", rt.orchestrator.worker_id)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    await stop.wait()
    log.info("worker stopping")
    await rt.orchestrator.stop()
    await hub.stop()


if __name__ == "__main__":
    asyncio.run(main())
