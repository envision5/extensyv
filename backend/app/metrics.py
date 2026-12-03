"""Prometheus metrics. Scrape /metrics with the METRICS_TOKEN bearer token."""
from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

registry = CollectorRegistry()

http_requests = Counter("extensyv_http_requests_total", "HTTP requests", ["method", "route", "status"],
                        registry=registry)
http_latency = Histogram("extensyv_http_request_seconds", "HTTP request latency", ["method", "route"],
                         registry=registry, buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10))
jobs_running = Gauge("extensyv_jobs_running", "Deliberation iterations running in this process", registry=registry)
jobs_total = Counter("extensyv_jobs_total", "Jobs finished", ["kind", "outcome"], registry=registry)
llm_calls = Counter("extensyv_llm_calls_total", "LLM station calls", ["station", "provider", "outcome"],
                    registry=registry)
ws_connections = Gauge("extensyv_ws_connections", "Open WebSocket connections in this process", registry=registry)
logins = Counter("extensyv_logins_total", "Login attempts", ["method", "outcome"], registry=registry)


class HttpMetrics:
    def observe_http(self, method: str, route: str, status: int, seconds: float) -> None:
        http_requests.labels(method, route, str(status)).inc()
        http_latency.labels(method, route).observe(seconds)


http_metrics = HttpMetrics()


def render() -> bytes:
    return generate_latest(registry)
