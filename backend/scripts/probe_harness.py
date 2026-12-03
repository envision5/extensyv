"""Probe the forked DeepSeek Harness runtime (profile `extensyv`) with the configured model, SearXNG and Extensyv MCP.

    python scripts/probe_harness.py ["task"] [--mcp-url http://127.0.0.1:8000/mcp/ --mcp-token ...]

Prints every event type the runtime emits, the tool calls, and the final answer. Uses a throw-away DSH_HOME.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.harness import HarnessEngine  # noqa: E402
from app.config import get_settings  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("task", nargs="?", default=(
        "Use web_search to find the current published per-user monthly price of Slack Business+. "
        "Reply with ONE JSON object: {\"price_usd_per_user_month\": number, \"source_url\": string}."))
    ap.add_argument("--mcp-url", default="")
    ap.add_argument("--mcp-token", default="")
    ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    st = get_settings()
    engine = HarnessEngine(st)
    home = Path(tempfile.mkdtemp(prefix="dsh-probe-"))
    counts: collections.Counter[str] = collections.Counter()
    t0 = time.time()

    def on_step(step: dict) -> None:
        counts[step["kind"]] += 1
        if step["kind"] in ("tool_call", "tool_result", "subagent", "error"):
            print(f"  {time.time() - t0:6.1f}s {step['kind']:<11} {json.dumps(step, default=str)[:240]}")

    def raw(m: str, p: dict) -> None:
        counts.update([m])
        ev = p.get("event") or {}
        if a.dump and m == "session.event":
            print("RAW", ev.get("type"), json.dumps(ev.get("data"), default=str)[:400])

    runtime = engine.open(home=home, persona="You are a research assistant for an Extensyv probe.",
                          mcp_url=a.mcp_url or None, mcp_token=a.mcp_token or None, on_raw=raw)
    try:
        result = runtime.ask(a.task, session_id="probe-1", on_step=on_step, timeout=300)
    finally:
        runtime.close()
    print("\nFINISH", result.finish_reason, f"{time.time() - t0:.1f}s")
    print("ANSWER", result.text[:1500])
    print("COUNTS", dict(counts))
    return 0 if result.finish_reason not in (None, "error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
