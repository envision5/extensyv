"""Validation for URLs that tenants configure and the server then calls (LLM endpoints, webhooks).

Blocks server-side request forgery: https only, no credentials in the URL, and every address the host resolves to
must be public (no loopback, private, link-local or cloud metadata ranges). Checked when saved and again before each
delivery (DNS can change). OUTBOUND_ALLOW_HOSTS lists extra hosts an operator trusts (e.g. an internal gateway).
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from ..config import get_settings
from .errors import Invalid


def _allowed_hosts() -> set[str]:
    return {h.strip().lower() for h in get_settings().outbound_allow_hosts.split(",") if h.strip()}


def check_url(url: str, *, host_suffixes: tuple[str, ...] = ()) -> str:
    u = urlparse(url.strip())
    host = (u.hostname or "").lower()
    if host in _allowed_hosts():
        if u.scheme not in ("https", "http"):
            raise Invalid("URL must be http(s)")
        return url.strip()
    if u.scheme != "https" or not host:
        raise Invalid("URL must be https://")
    if u.username or u.password:
        raise Invalid("URL must not contain credentials")
    if host_suffixes and not any(host == s.lstrip(".") or host.endswith(s) for s in host_suffixes):
        raise Invalid(f"URL host must end with one of {', '.join(host_suffixes)}")
    try:
        literal = ipaddress.ip_address(host)
        addrs = [literal]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, u.port or 443, proto=socket.IPPROTO_TCP)
        except OSError as e:
            raise Invalid(f"Cannot resolve {host}") from e
        addrs = [ipaddress.ip_address(i[4][0]) for i in infos]
    for a in addrs:
        if not a.is_global or a.is_multicast:
            raise Invalid(f"{host} resolves to a non-public address")
    return url.strip()


def hint(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.hostname}/…"
