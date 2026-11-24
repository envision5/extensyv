"""Create the demo Meenoe ("Q4 Vendor Consolidation") through the public API of a running backend.

    python scripts/seed_demo.py [--api http://127.0.0.1:8000] [--start-in-minutes 30]

Alice (owner, decider) and Carol (legal) have locked mandates. Bob's mandate is filled in but NOT locked:
in the demo, Bob opens it and clicks Lock, then Alice starts the Meenoe.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.demo_data import MANDATES, USERS, meenoe_payload  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--start-in-minutes", type=int, default=30)
    ap.add_argument("--ui", default="http://localhost:5173")
    a = ap.parse_args()

    with httpx.Client(base_url=a.api, timeout=30) as c:
        try:
            c.get("/health").raise_for_status()
        except httpx.HTTPError as e:
            print(f"Backend not reachable at {a.api}: {e}")
            return 1
        for u in USERS:
            r = c.post("/api/users", json=u)
            if r.status_code not in (201, 409):
                print("user failed:", r.text)
                return 1
        start = datetime.now(timezone.utc) + timedelta(minutes=a.start_in_minutes)
        r = c.post("/api/meenoes", json=meenoe_payload(start), headers={"X-User-Id": "alice"})
        if r.status_code != 201:
            print("create failed:", r.status_code, r.text)
            return 1
        m = r.json()
        for uid, mandate in MANDATES.items():
            c.put(f"/api/meenoes/{m['id']}/mandates/me", json=mandate, headers={"X-User-Id": uid}).raise_for_status()
        for uid in ("alice", "carol"):
            c.post(f"/api/meenoes/{m['id']}/mandates/me/lock", headers={"X-User-Id": uid}).raise_for_status()
    print(f"Seeded '{m['title']}' ({m['id']}).")
    print(f"  Open {a.ui}/meenoes/{m['id']}")
    print("  Alice: owner + decider. Carol: legal. Bob: mandate filled in, not yet locked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())