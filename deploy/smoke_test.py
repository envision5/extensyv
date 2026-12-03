"""Post-deploy smoke test: real SSO sign-in through Keycloak's login form, then authenticated API calls.

    python deploy/smoke_test.py --app https://extensyv.example.com --email you@acme.com --password '...'

Needs a Keycloak user that belongs to an organization known to Extensyv (see deploy/keycloak/bootstrap-org.sh and
`python -m app.cli create-org`). Exits non-zero on the first failed check.
"""
from __future__ import annotations

import argparse
import html
import re
import sys

import httpx

FORM = re.compile(r'<form[^>]+action="([^"]+)"')


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        sys.exit(1)


def page_text(markup: str) -> str:
    markup = re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", "", markup)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup)).strip()


def sign_in(c: httpx.Client, login_url: str, email: str, password: str) -> httpx.Response:
    """Fill the provider's forms (Keycloak Organizations asks for the e-mail first, then the password)."""
    page = c.get(login_url, follow_redirects=True)
    if login_url.startswith("http://localhost"):
        # Browsers send Secure cookies to http://localhost (a secure context); httpx does not. Local runs only.
        for ck in c.cookies.jar:
            ck.secure = False
    for _ in range(4):
        m = FORM.search(page.text)
        if not m:
            break
        fields = {}
        if 'name="username"' in page.text:
            fields["username"] = email
        if 'name="password"' in page.text:
            fields["password"] = password
        r = c.post(html.unescape(m.group(1)), data=fields)
        if r.status_code in (302, 303):
            return r
        page = r
    print("     provider said:", page_text(page.text)[:400])
    return page


def deliberate(c: httpx.Client, app: str, csrf: dict, user_id: str, timeout: float = 120) -> None:
    """Start a one-person Extensyv now and wait for the worker tier to put a card in the inbox."""
    import time
    from datetime import datetime, timedelta, timezone
    body = {"title": "Smoke deliberation", "start_time": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            "decisions": [{"title": "Pick a vendor", "decider_id": user_id, "decision_type": "vote", "options": [
                {"id": "a", "label": "Vendor A", "amount": 1000, "term_months": 12},
                {"id": "b", "label": "Vendor B", "amount": 1200, "term_months": 6}]}]}
    m = c.post(f"{app}/api/extensyvs", headers=csrf, json=body).json()
    check(c.post(f"{app}/api/extensyvs/{m['id']}/start", headers=csrf).status_code == 200, "start deliberation")
    end = time.time() + timeout
    while time.time() < end:
        cards = [x for x in c.get(f"{app}/api/cards", params={"status": "pending"}).json() if x["extensyv_id"] == m["id"]]
        if cards:
            check(True, f"worker produced a decision card ({cards[0]['card_type']})")
            return
        time.sleep(1)
    check(False, "worker produced a decision card in time")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default="http://localhost:8080")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--deliberate", action="store_true", help="also run a deliberation (creates test data)")
    a = ap.parse_args()
    app = a.app.rstrip("/")

    with httpx.Client(timeout=20, follow_redirects=False) as c:
        r = c.get(f"{app}/health/ready")
        check(r.status_code == 200 and r.json()["status"] == "ok", f"ready: {r.text}")
        check(c.get(f"{app}/api/me").status_code == 401, "anonymous /api/me is 401")
        r = c.get(f"{app}/")
        check("content-security-policy" in r.headers and "x-frame-options" in r.headers, "SPA security headers")
        check(c.get(f"{app}/metrics").status_code == 404 and c.get(f"{app}/docs").status_code == 404,
              "metrics and docs are not public")

        r = c.get(f"{app}/auth/login", params={"return_to": "/inbox"})
        check(r.status_code == 303 and "/protocol/openid-connect/auth" in r.headers["location"],
              "login redirects to the identity provider")
        r = sign_in(c, r.headers["location"], a.email, a.password)
        check(r.status_code in (302, 303) and "/auth/callback" in r.headers.get("location", ""),
              f"credentials accepted ({r.status_code})")
        r = c.get(r.headers["location"])
        check(r.status_code == 303 and r.headers["location"] == "/inbox",
              f"callback creates a session -> {r.headers.get('location')}")

        me = c.get(f"{app}/api/me")
        check(me.status_code == 200, "authenticated /api/me")
        me = me.json()
        print(f"     signed in as {me['user']['email']} in {me['org']['name']} ({me['membership']['role']})")
        csrf = {"X-CSRF-Token": me["csrf_token"]}
        body = {"title": "Smoke test", "start_time": "2030-01-01T00:00:00Z"}
        check(c.post(f"{app}/api/extensyvs", json=body).status_code == 403, "mutation without CSRF token is refused")
        r = c.post(f"{app}/api/extensyvs", headers=csrf, json=body)
        check(r.status_code == 201, "create an Extensyv")
        check(c.get(f"{app}/api/extensyvs/{r.json()['id']}/ledger/verify").json()["ok"], "ledger chain verifies")
        check(c.get(f"{app}/api/org/audit/verify").json()["ok"], "audit chain verifies")
        if a.deliberate:
            deliberate(c, app, csrf, me["user"]["id"])
        r = c.post(f"{app}/auth/logout", headers=csrf)
        check(r.status_code == 200 and bool(r.json()["logout_url"]), "logout returns the IdP end-session URL")
        check(c.get(f"{app}/api/me").status_code == 401, "session is gone after logout")
    print("smoke test passed")


if __name__ == "__main__":
    main()
