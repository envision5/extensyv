"""Promoting an outcome to a new Extensyv does not carry guests along, and participants are flagged as guests."""
from __future__ import annotations

from tests.conftest import h
from tests.test_formats import create, outcome, start


def test_promote_to_new_extensyv_leaves_guests_behind(client, people):
    m = create(client, "brainstorm", {"problem": "Onboarding new customers takes six weeks"})
    r = client.post(f"/api/extensyvs/{m['id']}/guests", headers=h("alice"),
                    json={"email": "vera@vendor.example", "name": "Vera Vendor", "authority_level": "consulted"})
    assert r.status_code == 201, r.text
    guest_id = r.json()["user_id"]
    parts = client.get(f"/api/extensyvs/{m['id']}", headers=h("alice")).json()["participants"]
    assert {p["user_id"]: p["is_guest"] for p in parts}[guest_id] is True
    assert not any(p["is_guest"] for p in parts if p["user_id"] != guest_id)

    start(client, m["id"])
    options = outcome(client, m["id"])["payload"]["options"]
    r = client.post(f"/api/extensyvs/{m['id']}/outcome/promote", headers=h("alice"),
                    json={"target": "new", "option_ids": [x["id"] for x in options[:2]]})
    assert r.status_code == 201, r.text
    promo = r.json()
    new = client.get(f"/api/extensyvs/{promo['extensyv_id']}", headers=h("alice")).json()
    assert guest_id not in {p["user_id"] for p in new["participants"]}
    record = client.get(f"/api/extensyvs/{m['id']}/outcome", headers=h("alice")).json()["payload"]["promotions"][0]
    assert record["guests_not_carried"] == [guest_id]
