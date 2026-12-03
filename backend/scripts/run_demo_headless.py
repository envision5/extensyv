"""Run the demo scenario end to end with whatever LLM is configured in .env, and print the transcript.

    python scripts/run_demo_headless.py            # stops at the first card, then plays the takeover/handback pass
    python scripts/run_demo_headless.py --first    # only the first pass
It uses a throw-away database and the local bus; nothing touches your real data.
"""
from __future__ import annotations

import argparse
import logging
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.config import Settings  # noqa: E402
from app.demo_data import MANDATES, extensyv_payload  # noqa: E402
from app.main import app  # noqa: E402
from app.runtime import build_runtime, set_runtime  # noqa: E402


logging.getLogger('httpx').setLevel(logging.WARNING)


_headers: dict[str, dict] = {}


def h(u: str) -> dict:
    from app.devtools import session_headers
    if u not in _headers:
        _headers[u] = session_headers(u)
    return _headers[u]


def wait(fn, what: str, timeout: float = 240):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.5)
    raise SystemExit(f"timed out waiting for {what}")


def show_thread(c: TestClient, did: str, since: int) -> int:
    last = since
    for m in c.get(f"/api/decisions/{did}/messages", headers=h("alice")).json():
        if m["seq"] <= since:
            continue
        last = max(last, m["seq"])
        print(f"  i{m['iteration']} R{m['round']} {m['kind']:<11} {m['actor_name']:<13} {m['content']}")
    return last


def show_card(card: dict) -> None:
    p = card["payload"]
    print(f"\n  CARD [{p['card_type']}] {p['summary']}  (confidence {p['confidence']}, stakes {p['stakes']}, "
          f"reversible {p['reversible']})")
    print(f"  OBJECTION: {p['strongest_objection']}")
    for e in p["escalations"]:
        print(f"  FLAG: {e['note']}")
    print(f"  blockers: {card['blockers']}\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--first", action="store_true")
    a = ap.parse_args()
    tmp = tempfile.mkdtemp()
    s = Settings(db_url=f"sqlite:///{Path(tmp, 'headless.db').as_posix()}", bus="local", step_delay_seconds=0)
    print(f"LLM: {s.llm_provider} {s.llm_base_url if s.llm_provider == 'openai' else ''} {s.model_for('proposal')}")
    db.configure(s.db_url)
    set_runtime(build_runtime(settings=s))
    with TestClient(app) as c:
        from app.devtools import seed_demo_people
        seed_demo_people()
        m = c.post("/api/extensyvs", json=extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=1)),
                   headers=h("alice")).json()
        for uid, mandate in MANDATES.items():
            c.put(f"/api/extensyvs/{m['id']}/mandates/me", json=mandate, headers=h(uid))
        for uid in MANDATES:
            c.post(f"/api/extensyvs/{m['id']}/mandates/me/lock", headers=h(uid))
        c.post(f"/api/extensyvs/{m['id']}/start", headers=h("alice"))
        did = next(d["id"] for d in c.get(f"/api/extensyvs/{m['id']}/decisions", headers=h("alice")).json()
                   if d["title"] == "Acme renewal")

        def card_for(iteration: int):
            return next((x for x in c.get("/api/cards", params={"status": "pending"}, headers=h("alice")).json()
                         if x["decision_id"] == did and x["iteration"] == iteration), None)

        t = time.time()
        try:
            card = wait(lambda: card_for(1), "first card", timeout=150)
        except SystemExit:
            d = c.get(f"/api/decisions/{did}", headers=h("alice")).json()
            print('\nSTALLED. decision:', d['status'], d['phase'], 'iteration', d['iteration'])
            show_thread(c, did, 0)
            return 1
        print(f"\n=== PASS 1 ({time.time() - t:.0f}s) ===")
        seq = show_thread(c, did, 0)
        show_card(card)
        if a.first:
            return 0

        print("=== Alice takes over: 'Push for 12 months + exit clause, not 18.' ===")
        c.post(f"/api/cards/{card['id']}/respond", headers=h("alice"),
               json={"response": "takeover", "note": "Push for 12 months + exit clause, not 18."})
        c.post(f"/api/decisions/{did}/resume", headers=h("alice"))
        t = time.time()
        card = wait(lambda: card_for(2), "second card")
        print(f"\n=== PASS 2 ({time.time() - t:.0f}s) ===")
        seq = show_thread(c, did, seq)
        show_card(card)
        opts = c.get(f"/api/decisions/{did}", headers=h("alice")).json()["options"]
        print("  options now:", [o["label"] for o in opts])
    set_runtime(None)
    db.get_engine().dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
