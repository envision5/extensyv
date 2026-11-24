"""Operator commands.

    python -m app.cli create-org --name "Globex" --slug globex --external-id globex --owner-email ceo@globex.com
    python -m app.cli add-member --org globex --email jane@globex.com --role admin [--functional legal]
    python -m app.cli seed-demo            # development only: Acme Corp, Alice/Bob/Carol/Dana, the demo Meenoe
    python -m app.cli verify-ledgers       # recompute every hash chain; non-zero exit if any is broken
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from sqlmodel import select

from .config import get_settings
from .db import init_db, session_scope
from .models import Meenoe, Organization
from .services import audit, ledger, orgs


def _org(s, ref: str) -> Organization:  # noqa: ANN001
    org = s.get(Organization, ref) or s.exec(select(Organization).where(Organization.slug == ref)).first()
    if not org:
        sys.exit(f"No organization {ref!r}")
    return org


def create_org(a: argparse.Namespace) -> None:
    with session_scope() as s:
        org = orgs.create_org(s, a.name, slug=a.slug, external_id=a.external_id,
                              settings={"jit_provisioning": a.jit})
        owner = orgs.ensure_user(s, a.owner_email, a.owner_name or "")
        orgs.add_member(s, org.id, owner, role="owner")
        audit.record(org.id, "org_created", "cli", target_id=org.id, payload={"owner": owner.id})
        print(f"Created {org.name} ({org.id}), slug={org.slug}, owner={owner.email}")


def add_member(a: argparse.Namespace) -> None:
    with session_scope() as s:
        org = _org(s, a.org)
        user = orgs.ensure_user(s, a.email, a.name or "")
        m = orgs.add_member(s, org.id, user, role=a.role, functional=a.functional or [])
        audit.record(org.id, "member_added", "cli", target_id=user.id, payload={"role": m.role})
        print(f"{user.email} is {m.role} of {org.name}")


def seed_demo(a: argparse.Namespace) -> None:
    if get_settings().env == "production":
        sys.exit("seed-demo is for development only")
    from .demo_data import MANDATES, meenoe_payload
    from .devtools import seed_demo_people
    from .services import meenoes as meenoe_svc

    with session_scope() as s:
        org = seed_demo_people(s)
        if a.people_only:
            print(f"Seeded people in {org.name}")
            return
        p = meenoe_payload(datetime.now(timezone.utc) + timedelta(minutes=a.start_in_minutes))
        m = meenoe_svc.create_meenoe(
            s, org.id, "alice", title=p["title"], objective=p["objective"], agenda=p["agenda"],
            constraint_list=p["constraints"], start_time=datetime.fromisoformat(p["start_time"]),
            duration_minutes=p["duration_minutes"], invitees=p["invitees"], decision_specs=p["decisions"])
        for uid, mandate in MANDATES.items():
            meenoe_svc.set_mandate(s, m.id, uid, preferences=mandate["preferences"], rules=mandate["rules"],
                                   escalation_thresholds=mandate["escalation_thresholds"])
        from .models import Mandate
        from .util import utcnow
        for uid in ("alice", "carol"):  # Bob locks his own in the demo
            row = s.exec(select(Mandate).where(Mandate.meenoe_id == m.id, Mandate.user_id == uid)).first()
            row.locked, row.locked_at = True, utcnow()
            s.add(row)
            s.commit()  # release the write lock before the ledger opens its own transaction
            ledger.record(m.id, "mandate_locked", uid, {"configured": True})
        print(f"Seeded '{m.title}' ({m.id}) in {org.name}. Sign in as alice@acme.example, bob@, carol@, dana@ (acme.example)")


def verify_ledgers(_: argparse.Namespace) -> None:
    bad = 0
    with session_scope() as s:
        for m in s.exec(select(Meenoe)).all():
            r = ledger.verify(s, m.id)
            if not r["ok"]:
                bad += 1
                print(f"BROKEN ledger {m.id} at {r['broken_at']}")
        for org in s.exec(select(Organization)).all():
            r = audit.verify(s, org.id)
            if not r["ok"]:
                bad += 1
                print(f"BROKEN audit log {org.id} at {r['broken_at']}")
    print("all chains verified" if not bad else f"{bad} broken chain(s)")
    sys.exit(1 if bad else 0)


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-org")
    c.add_argument("--name", required=True)
    c.add_argument("--slug")
    c.add_argument("--external-id", help="organization alias sent by the identity provider")
    c.add_argument("--owner-email", required=True)
    c.add_argument("--owner-name")
    c.add_argument("--jit", action="store_true", help="create members on first SSO login")
    c.set_defaults(fn=create_org)
    m = sub.add_parser("add-member")
    m.add_argument("--org", required=True)
    m.add_argument("--email", required=True)
    m.add_argument("--name")
    m.add_argument("--role", default="member", choices=["owner", "admin", "member", "auditor"])
    m.add_argument("--functional", action="append")
    m.set_defaults(fn=add_member)
    d = sub.add_parser("seed-demo")
    d.add_argument("--start-in-minutes", type=int, default=30)
    d.add_argument("--people-only", action="store_true")
    d.set_defaults(fn=seed_demo)
    v = sub.add_parser("verify-ledgers")
    v.set_defaults(fn=verify_ledgers)
    a = ap.parse_args()
    init_db()
    a.fn(a)


if __name__ == "__main__":
    main()
