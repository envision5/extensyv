"""Cross-cutting HTTP protection: rate limits, security headers, body size limit, request IDs, structured logs."""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import time
import uuid
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("extensyv.http")

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
user_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("user_id", default="-")
org_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("org_id", default="-")
_RID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
# Multipart document uploads may exceed the general body limit, up to `upload_max` (plus multipart framing).
UPLOAD_PATHS = re.compile(r"^/api/(extensyvs/[^/]+|library)/documents/?$")
MULTIPART_OVERHEAD = 64 * 1024


# ----------------------------------------------------------------------------------------------- logging
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname, "logger": record.name, "msg": record.getMessage(),
            "request_id": request_id_var.get(), "user_id": user_id_var.get(), "org_id": org_id_var.get(),
        }
        for key in ("method", "path", "status", "duration_ms", "client_ip"):
            if hasattr(record, key):
                out[key] = getattr(record, key)
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def configure_logging(json_logs: bool) -> None:
    root = logging.getLogger()
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter() if json_logs else
                         logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").disabled = True  # replaced by our access log (no query strings)


# ----------------------------------------------------------------------------------------------- rate limiting
class RateLimiter:
    """Fixed-window counters. Redis when configured (shared by all replicas), otherwise in-process."""

    def __init__(self, redis_url: str = ""):
        self._redis = None
        if redis_url:
            import redis.asyncio as aioredis
            self._redis = aioredis.from_url(redis_url, encoding="utf-8", decode_responses=True)
        self._mem: dict[str, tuple[int, int]] = {}
        self._lock = asyncio.Lock()

    async def hit(self, key: str, limit: int, window: int = 60) -> bool:
        """Count one request; False when the caller is over `limit` in the current window."""
        if limit <= 0:
            return True
        bucket = int(time.time() // window)
        k = f"rl:{key}:{bucket}"
        if self._redis is not None:
            try:
                n = await self._redis.incr(k)
                if n == 1:
                    await self._redis.expire(k, window + 5)
                return n <= limit
            except Exception:  # noqa: BLE001 - fail open on a Redis outage, but say so
                log.warning("rate limiter: redis unavailable, allowing request")
                return True
        async with self._lock:
            if len(self._mem) > 50_000:
                self._mem = {kk: v for kk, v in self._mem.items() if v[0] == bucket}
            b, n = self._mem.get(k, (bucket, 0))
            self._mem[k] = (bucket, n + 1)
            return n + 1 <= limit

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()


def client_ip(scope_or_request: Any) -> str:
    client = getattr(scope_or_request, "client", None) or (scope_or_request.get("client")
                                                           if isinstance(scope_or_request, dict) else None)
    if client:
        return client[0] if isinstance(client, tuple) else client.host
    return "unknown"


def safe_return_to(path: str | None) -> str:
    """Only same-site relative paths: blocks open redirects such as //evil.com or /\\evil.com."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path or len(path) > 500:
        return "/"
    if any(c in path for c in "\r\n\t"):
        return "/"
    return path


# ----------------------------------------------------------------------------------------------- middleware
class SecurityMiddleware:
    """Request id, access log, security headers, body size limit and global rate limit, as one ASGI layer."""

    def __init__(self, app: ASGIApp, *, max_body: int, hsts: bool, limiter: RateLimiter | None = None,
                 api_limit: int = 0, metrics=None, upload_max: int = 0):  # noqa: ANN001
        self.app, self.max_body, self.hsts, self.limiter, self.api_limit = app, max_body, hsts, limiter, api_limit
        self.metrics = metrics
        self.upload_max = max(max_body, upload_max + MULTIPART_OVERHEAD if upload_max else 0)

    def body_limit(self, method: str, path: str, content_type: str) -> int:
        """The hard cap for this request: larger only for multipart POSTs to the document upload endpoints."""
        if method == "POST" and content_type.lower().startswith("multipart/form-data") and UPLOAD_PATHS.match(path):
            return self.upload_max
        return self.max_body

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        rid = headers.get("x-request-id", "")
        rid = rid if _RID.match(rid) else uuid.uuid4().hex
        request_id_var.set(rid)
        user_id_var.set("-")
        org_id_var.set("-")
        if scope["type"] == "websocket":
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET")
        start = time.perf_counter()
        status_holder = {"status": 500}

        async def send_json(status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            await send_wrapped({"type": "http.response.start", "status": status,
                                "headers": [(b"content-type", b"application/json"),
                                            (b"content-length", str(len(data)).encode())]})
            await send_wrapped({"type": "http.response.body", "body": data})

        async def send_wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                h = list(message.get("headers", []))
                h.append((b"x-request-id", rid.encode()))
                h += [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
                      (b"referrer-policy", b"strict-origin-when-cross-origin"),
                      (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                      (b"cross-origin-opener-policy", b"same-origin")]
                if self.hsts:
                    h.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
                if path.startswith(("/api", "/auth", "/scim")):
                    h += [(b"cache-control", b"no-store"),
                          (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")]
                message["headers"] = h
            await send(message)

        try:
            declared = int(headers.get("content-length") or 0)
        except ValueError:
            declared = 0
        max_body = self.body_limit(method, path, headers.get("content-type", ""))
        if declared > max_body:
            await send_json(413, {"detail": "Request body too large"})
            self._log(method, path, 413, start, scope)
            return
        if self.limiter and self.api_limit and path.startswith("/api") and method != "OPTIONS":
            if not await self.limiter.hit(f"ip:{client_ip(scope)}", self.api_limit):
                await send_json(429, {"detail": "Too many requests"})
                self._log(method, path, 429, start, scope)
                return

        received = 0

        async def receive_limited() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_body:
                    raise _BodyTooLarge()
            return message

        try:
            await self.app(scope, receive_limited, send_wrapped)
        except _BodyTooLarge:
            await send_json(413, {"detail": "Request body too large"})
        finally:
            self._log(method, path, status_holder["status"], start, scope)

    def _log(self, method: str, path: str, status: int, start: float, scope: Scope) -> None:
        ms = round((time.perf_counter() - start) * 1000, 1)
        if self.metrics is not None:
            route = scope.get("route")
            template = getattr(route, "path", None) or ("unmatched" if status == 404 else path.split("?")[0])
            self.metrics.observe_http(method, template, status, ms / 1000)
        if path in ("/health", "/health/live", "/health/ready", "/metrics"):
            return
        log.info("%s %s %s", method, path, status,
                 extra={"method": method, "path": path, "status": status, "duration_ms": ms,
                        "client_ip": client_ip(scope)})


class _BodyTooLarge(Exception):
    pass
