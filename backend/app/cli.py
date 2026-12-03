"""Operator commands.

    python -m app.cli create-org --name "Globex" --slug globex --external-id globex --owner-email ceo@globex.com
    python -m app.cli add-member --org globex --email jane@globex.com --role admin [--functional legal]
    python -m app.cli seed-demo            # development only: Acme Corp, Alice/Bob/Carol/Dana, the demo Extensyv
    python -m app.cli seed-activities      # development only: the demo polls, course and signature request
    python -m app.cli verify-ledgers       # recompute every hash chain; non-zero exit if any is broken
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from sqlmodel import select

from .config import get_settings
from .db import init_db, session_scope
from .models import Extensyv, Organization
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
    from .demo_data import MANDATES, extensyv_payload
    from .devtools import seed_demo_people
    from .services import extensyvs as extensyv_svc

    with session_scope() as s:
        org = seed_demo_people(s)
        if a.people_only:
            print(f"Seeded people in {org.name}")
            return
        p = extensyv_payload(datetime.now(timezone.utc) + timedelta(minutes=a.start_in_minutes))
        m = extensyv_svc.create_extensyv(
            s, org.id, "alice", title=p["title"], objective=p["objective"], agenda=p["agenda"],
            constraint_list=p["constraints"], start_time=datetime.fromisoformat(p["start_time"]),
            duration_minutes=p["duration_minutes"], invitees=p["invitees"], decision_specs=p["decisions"])
        for uid, mandate in MANDATES.items():
            extensyv_svc.set_mandate(s, m.id, uid, preferences=mandate["preferences"], rules=mandate["rules"],
                                   escalation_thresholds=mandate["escalation_thresholds"])
        from .models import Mandate
        from .util import utcnow
        for uid in ("alice", "carol"):  # Bob locks his own in the demo
            row = s.exec(select(Mandate).where(Mandate.extensyv_id == m.id, Mandate.user_id == uid)).first()
            row.locked, row.locked_at = True, utcnow()
            s.add(row)
            s.commit()  # release the write lock before the ledger opens its own transaction
            ledger.record(m.id, "mandate_locked", uid, {"configured": True})
        print(f"Seeded '{m.title}' ({m.id}) in {org.name}. Sign in as alice@acme.example, bob@, carol@, dana@ (acme.example)")
        print("When the Extensyv has started, add the demo polls, course and signature request:")
        print(f"    python -m app.cli seed-activities --extensyv {m.id}")


def seed_activities(a: argparse.Namespace) -> None:
    """Add the demo follow-ups to an Extensyv that has started: a poll with a result, a poll still waiting,
    a course one learner has passed, and a document one person has signed. Everything goes through the
    real services, so the ledger holds the same events it would in production."""
    from .demo_activities import add
    from .models import Course, Extensyv, Poll, SignatureRequest

    with session_scope() as s:
        m = s.get(Extensyv, a.extensyv) if a.extensyv else s.exec(
            select(Extensyv).where(Extensyv.owner_id == a.actor).order_by(Extensyv.created_at.desc())).first()
        if m is None:
            sys.exit("No Extensyv found. Run 'python -m app.cli seed-demo' first.")
        title, status = m.title, m.status
        if status not in ("running", "closed"):
            sys.exit(f"'{title}' is {status}. Start it first (open it as {a.actor} and press 'Start now'), "
                     f"then run this again.")
        already = sum(len(s.exec(select(t.id).where(t.extensyv_id == m.id)).all()) for t in (Poll, Course, SignatureRequest))
        if already:
            print(f"'{title}' already carries {already} activit{'y' if already == 1 else 'ies'}. Nothing was added.")
            return
        made = add(s, m.id, a.actor)
    print(f"Added the demo activities to '{title}':")
    print(f"  poll     {made['poll_closed']}  (closed, with a result)")
    print(f"  poll     {made['poll_open']}  (open, waiting for a vote)")
    print(f"  course   {made['course']}  (published, one learner passed)")
    print(f"  signature {made['signature']}  (one signed, one to sign)")


def verify_ledgers(_: argparse.Namespace) -> None:
    bad = 0
    with session_scope() as s:
        for m in s.exec(select(Extensyv)).all():
            r = ledger.verify(s, m.id)
            if not r["ok"]:
                bad += 1
                print(f"BROKEN ledger {m.id}: {r['reason']}" + (f" at {r['broken_at']}" if r["broken_at"] else ""))
        for org in s.exec(select(Organization)).all():
            r = audit.verify(s, org.id)
            if not r["ok"]:
                bad += 1
                ids = ", ".join(r["missing_extensyvs"] + r["unregistered_extensyvs"])
                print(f"BROKEN audit log {org.id}: {r['reason']}" + (f" at {r['broken_at']}" if r["broken_at"] else "")
                      + (f" ({ids})" if ids else ""))
    print("all chains verified" if not bad else f"{bad} broken chain(s)")
    sys.exit(1 if bad else 0)


def anchor_chains(_: argparse.Namespace) -> None:
    """Record a head for every chain that has events and none. Trust on first use: run it once, on a database whose
    chains you accept as they are (migration 0004 does this on upgrade). Chains that already have a head are untouched."""
    from .services import chain

    with session_scope() as s:
        made = chain.anchor_missing_heads(s)
    registered = audit.register_missing_extensyvs()
    if made or registered:
        audit.record(None, "chains_anchored", "system", payload={"chains": made, "extensyvs_registered": registered})
    print(f"anchored {made} chain(s), registered {registered} Extensyv(s)" if made or registered
          else "every chain already has a recorded head and every Extensyv is registered")


def rewrap_keys(_: argparse.Namespace) -> None:
    """Key rotation: re-encrypt every wrapped key and organization secret with the active KEK. Put the new key first
    in DATA_ENCRYPTION_KEYS (keep the old one after it), run this, then remove the old key."""
    from . import crypto
    from .models import OrgLlmConfig, UserKey, Webhook
    ring = crypto.keyring()
    n = 0
    failed: list[str] = []
    with session_scope() as s:
        for row in s.exec(select(UserKey)).all():
            if ring.kid_of(row.wrapped_key) != ring.active:
                aad = f"user-key:{row.user_id}"
                row.wrapped_key = ring.encrypt(ring.decrypt(row.wrapped_key, aad), aad)
                s.add(row)
                n += 1
        for row in s.exec(select(OrgLlmConfig)).all():
            if row.api_key_enc and ring.kid_of(row.api_key_enc) != ring.active:
                aad = f"llm-api-key:{row.org_id}"
                row.api_key_enc = ring.encrypt(ring.decrypt(row.api_key_enc, aad), aad)
                s.add(row)
                n += 1
        for row in s.exec(select(Webhook)).all():
            for field, purpose in (("url_enc", "webhook-url"), ("secret_enc", "webhook-secret")):
                value = getattr(row, field)
                if value and ring.kid_of(value) != ring.active:
                    aad = f"{purpose}:{row.org_id}"
                    setattr(row, field, ring.encrypt(ring.decrypt(value, aad), aad))
                    s.add(row)
                    n += 1
        from .models import Document
        for row in s.exec(select(Document)).all():  # per-file data keys (services/knowledge.py _seal_file)
            if row.wrapped_key and ring.kid_of(row.wrapped_key) != ring.active:
                aad = f"document-key:{row.id}"
                row.wrapped_key = ring.encrypt(ring.decrypt(row.wrapped_key, aad), aad)
                s.add(row)
                n += 1
        n += _rewrap_integrations(s, ring, failed)
        s.commit()
    print(f"re-wrapped {n} value(s) with key {ring.active}")
    if failed:
        print(f"could not re-wrap {len(failed)} value(s) (unknown binding): {', '.join(failed[:20])}")
        sys.exit(1)


def _rewrap_integrations(s, ring, failed: list[str]) -> int:  # noqa: ANN001
    """Integration tokens (crypto.encrypt_secret: aad "<purpose>:<owner>"). The binding is tried from the known
    purposes; values that match none are reported, not dropped. Secrets nested in `meta` are not covered."""
    from . import crypto
    from .models import IntegrationConnection, IntegrationSettings
    from .models.integrations import ORG_OWNER

    def rewrap(value: str | None, candidates: list[str], label: str) -> str | None:
        if not value or ring.kid_of(value) == ring.active:
            return None
        for aad in candidates:
            try:
                plain = ring.decrypt(value, aad)
            except crypto.CryptoError:
                continue
            return ring.encrypt(plain, aad)
        failed.append(label)
        return None

    n = 0
    for row in s.exec(select(IntegrationConnection)).all():
        owner = row.org_id if row.owner_key == ORG_OWNER else row.owner_key
        for field, whats in (("access_token_enc", ("access", "app-password")), ("refresh_token_enc", ("refresh",))):
            cands = [f"integration:{row.provider}:{w}:{o}" for w in whats for o in dict.fromkeys((owner, row.org_id))]
            new = rewrap(getattr(row, field), cands, f"integration_connections.{field}:{row.id}")
            if new:
                setattr(row, field, new)
                s.add(row)
                n += 1
    for row in s.exec(select(IntegrationSettings)).all():
        new = rewrap(row.webhook_secret_enc, [f"integration:webhook-secret:{row.org_id}"],
                     f"integration_settings.webhook_secret_enc:{row.org_id}")
        if new:
            row.webhook_secret_enc = new
            s.add(row)
            n += 1
    return n


def new_key(_: argparse.Namespace) -> None:
    import base64
    import os
    import time
    print(f"k{time.strftime('%Y%m%d')}:{base64.b64encode(os.urandom(32)).decode()}")


def vapid_keys(_: argparse.Namespace) -> None:
    """Print a VAPID key pair for web push (set VAPID_PRIVATE_KEY and VAPID_PUBLIC_KEY)."""
    from .pings import push
    private, public = push.generate_vapid_keys()
    print(f"VAPID_PRIVATE_KEY={private}")
    print(f"VAPID_PUBLIC_KEY={public}")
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
    # Far enough ahead that the scheduler does not lock Bob's mandate and start the Extensyv while the demo is being
    # set up or filmed: the demo starts when Alice presses "Start now".
    d.add_argument("--start-in-minutes", type=int, default=600)
    d.add_argument("--people-only", action="store_true")
    d.set_defaults(fn=seed_demo)
    ac = sub.add_parser("seed-activities",
                         help="add the demo polls, course and signature request to an Extensyv that has started")
    ac.add_argument("--extensyv", help="the Extensyv to add them to (default: the newest one of the actor)")
    ac.add_argument("--actor", default="alice", help="the owner of the Extensyv (default: alice)")
    ac.set_defaults(fn=seed_activities)
    v = sub.add_parser("verify-ledgers")
    v.set_defaults(fn=verify_ledgers)
    a = sub.add_parser("anchor-chains", help="record a head for chains that have events but none (trust on first use)")
    a.set_defaults(fn=anchor_chains)
    r = sub.add_parser("rewrap-keys", help="re-encrypt secrets with the first key in DATA_ENCRYPTION_KEYS")
    r.set_defaults(fn=rewrap_keys)
    k = sub.add_parser("new-key", help="print a new DATA_ENCRYPTION_KEYS entry")
    k.set_defaults(fn=new_key)
    v = sub.add_parser("vapid-keys", help="print a VAPID key pair for web push notifications")
    v.set_defaults(fn=vapid_keys)
    a = ap.parse_args()
    if a.fn in (new_key, vapid_keys):
        a.fn(a)
        return
    init_db()
    a.fn(a)


if __name__ == "__main__":
    main()
