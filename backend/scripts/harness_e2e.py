"""Run the demo deliberation with full harness agents against a live server, and print what each agent did.

    python scripts/harness_e2e.py [--port 8101] [--parallel 1] [--timeout 600]

Starts its own backend (throw-away SQLite database, AGENT_ENGINE=harness, development sign-in) on --port, seeds
Acme Corp, locks everyone's mandate, starts the Extensyv and waits for the first card on "Acme renewal". Uses the model
in backend/.env and the SearXNG instance at SEARXNG_URL. Real model calls: this costs tokens.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8101)
    ap.add_argument("--parallel", type=int, default=1)
    ap.add_argument("--timeout", type=float, default=900)
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="extensyv-harness-e2e-"))
    env = {**os.environ, "DB_URL": f"sqlite:///{(tmp / 'e2e.db').as_posix()}", "AGENT_ENGINE": "harness",
           "DEV_LOGIN_ENABLED": "true", "BUS": "local", "STEP_DELAY_SECONDS": "0", "EMAIL_BACKEND": "none",
           "PUBLIC_URL": f"http://127.0.0.1:{a.port}", "MCP_INTERNAL_URL": f"http://127.0.0.1:{a.port}/mcp/",
           "HARNESS_HOME": str(tmp / "agents"), "HARNESS_MAX_PARALLEL": str(a.parallel), "PYTHONIOENCODING": "utf-8"}
    py = sys.executable
    subprocess.run([py, "-m", "app.cli", "seed-demo", "--start-in-minutes", "600"], cwd=BACKEND, env=env, check=True)
    log = open(tmp / "server.log", "w", encoding="utf-8")  # noqa: SIM115
    server = subprocess.Popen([py, "-m", "uvicorn", "app.main:app", "--port", str(a.port)], cwd=BACKEND, env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{a.port}"
    t0 = time.time()
    try:
        for _ in range(60):
            try:
                if httpx.get(f"{base}/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        clients = {}
        for who in ("alice", "bob", "carol"):
            c = httpx.Client(base_url=base, timeout=30)
            c.post("/auth/dev-login", json={"email": f"{who}@acme.example"}).raise_for_status()
            c.headers["X-CSRF-Token"] = c.get("/api/me").json()["csrf_token"]
            clients[who] = c
        alice = clients["alice"]
        print("engine:", alice.get("/api/system").json().get("agents"))
        extensyv = alice.get("/api/extensyvs").json()[0]
        mid = extensyv["id"]
        clients["bob"].post(f"/api/extensyvs/{mid}/mandates/me/lock").raise_for_status()
        alice.post(f"/api/extensyvs/{mid}/start").raise_for_status()
        did = next(d["id"] for d in alice.get(f"/api/extensyvs/{mid}/decisions").json() if d["title"] == "Acme renewal")
        seen = 0
        card = None
        while time.time() - t0 < a.timeout:
            msgs = alice.get(f"/api/decisions/{did}/messages").json()
            for m in msgs:
                if m["seq"] <= seen:
                    continue
                seen = m["seq"]
                agent = (m.get("metadata") or {}).get("agent")
                print(f"\n[{time.time() - t0:5.0f}s] r{m['round']} {m['kind']:<10} {m['actor_name']}: {m['content'][:400]}")
                if agent:
                    if agent.get("engine") == "harness":
                        print(f"   harness: {agent['seconds']}s, {agent['model_requests']} model requests, "
                              f"{agent['tool_calls']} tool calls ({agent['web_searches']} searches, "
                              f"{agent['web_fetches']} fetches), subagents {agent['subagents']}")
                        for s in agent["steps"]:
                            if s["kind"] == "tool_call":
                                print(f"     · {s['actor']:<10} {s['tool']} {s['input'][:140]}")
                    else:
                        print(f"   FALLBACK to single call: {agent.get('fallback_reason')}")
            cards = [x for x in alice.get("/api/cards", params={"status": "pending"}).json() if x["decision_id"] == did]
            if cards:
                card = cards[0]
                break
            time.sleep(2)
        if not card:
            print("\nno card within the timeout; server log:", tmp / "server.log")
            return 1
        p = card["payload"]
        print(f"\nCARD [{p['card_type']}] after {time.time() - t0:.0f}s: {p['summary']}")
        print("  recommendation:", p["recommendation"])
        print("  strongest objection:", p["strongest_objection"])
        usage = alice.get("/api/org/usage").json()
        print("  usage this month:", usage["months"][0] if usage["months"] else None)
        return 0
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
        log.close()
        print("artifacts:", tmp)


if __name__ == "__main__":
    raise SystemExit(main())
