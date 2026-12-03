"""HTTP plumbing shared by every connector: one client factory (tests swap in httpx.MockTransport), errors that
never contain tokens, and JSON helpers."""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import httpx

from ..config import get_settings

log = logging.getLogger("extensyv.integrations")

# Tests set this to `lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))`.
client_factory: Callable[[], httpx.AsyncClient] | None = None


class ProviderError(Exception):
    """An external API refused or failed. `status` is the HTTP status (0 for network errors)."""

    def __init__(self, provider: str, message: str, status: int = 0, retryable: bool = False):
        super().__init__(f"{provider}: {message}")
        self.provider, self.status, self.retryable = provider, status, retryable


class NotConnected(Exception):
    """The organization or user has no usable connection for a provider."""


def client() -> httpx.AsyncClient:
    if client_factory is not None:
        return client_factory()
    return httpx.AsyncClient(timeout=get_settings().integrations_timeout, follow_redirects=False,
                             headers={"User-Agent": "Extensyv-Integrations/1.0"})


def _detail(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return r.text[:200]
    if isinstance(body, dict):
        for key in ("error_description", "errorMessages", "errors", "error", "message"):
            if body.get(key):
                return str(body[key])[:300]
    return str(body)[:200]


def check(provider: str, r: httpx.Response) -> httpx.Response:
    if 200 <= r.status_code < 300:
        return r
    retryable = r.status_code in (408, 425, 429) or r.status_code >= 500
    raise ProviderError(provider, f"HTTP {r.status_code}: {_detail(r)}", r.status_code, retryable)


async def call(provider: str, method: str, url: str, *, token: str | None = None, json: Any = None,
               data: Any = None, params: Any = None, headers: dict[str, str] | None = None,
               follow_redirects: bool = False, raw: bool = False) -> Any:
    """One request. Returns parsed JSON (or the response when `raw`). Bearer token goes in a header only."""
    hdrs = {"Accept": "application/json", **(headers or {})}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    try:
        async with client() as http:
            r = await http.request(method, url, json=json, data=data, params=params, headers=hdrs,
                                   follow_redirects=follow_redirects)
    except httpx.HTTPError as e:
        raise ProviderError(provider, f"network error: {type(e).__name__}", 0, True) from e
    check(provider, r)
    if raw:
        return r
    if r.status_code == 204 or not r.content:
        return {}
    try:
        return r.json()
    except ValueError as e:
        raise ProviderError(provider, "invalid JSON response", r.status_code) from e
