"""Hosted acceptance checks: authentication, account isolation and CORS against a running deployment.

    export API_BASE=https://<api-host>  SUPABASE_URL=https://<ref>.supabase.co
    export SUPABASE_PUBLISHABLE_KEY=sb_publishable_...            # browser-safe key
    read -rs USER_A_PASSWORD; export USER_A_PASSWORD               # typed, never echoed or stored
    read -rs USER_B_PASSWORD; export USER_B_PASSWORD
    export USER_A_EMAIL=owner@example.com USER_B_EMAIL=reviewer@example.com
    export FRONTEND_ORIGIN=https://<app>.vercel.app
    python scripts/acceptance_hosted.py

Read-only: it signs in as two accounts, lists their documents and then tries to READ the other account's document,
file link, job and analysis (every one must answer 404). It never creates, changes or deletes anything and never
prints a token, password or policy content (ids are shortened). Exit code 0 = every check passed.
"""
from __future__ import annotations

import json
import os
import ssl
import sys
import urllib.error
import urllib.request

API = os.environ.get("API_BASE", "").rstrip("/")
SUPA = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "")
ORIGIN = os.environ.get("FRONTEND_ORIGIN", "")
results: list[tuple[str, bool, str]] = []


def http(method: str, url: str, headers=None, body=None):
    req = urllib.request.Request(url, method=method, headers=headers or {},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as r:
            raw = r.read()
            try:
                return r.status, (json.loads(raw) if raw else None), dict(r.headers)
            except ValueError:                       # e.g. an empty or plain-text CORS preflight answer
                return r.status, None, dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw), dict(e.headers)
        except ValueError:
            return e.code, None, dict(e.headers)


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def sign_in(label: str) -> str | None:
    email, pw = os.environ.get(f"USER_{label}_EMAIL", ""), os.environ.get(f"USER_{label}_PASSWORD", "")
    if not (email and pw):
        check(f"account {label}: credentials supplied", False, "set USER_%s_EMAIL / USER_%s_PASSWORD" % (label, label))
        return None
    status, body, _ = http("POST", f"{SUPA}/auth/v1/token?grant_type=password",
                           {"apikey": KEY, "Content-Type": "application/json"}, {"email": email, "password": pw})
    ok = status == 200 and bool(body and body.get("access_token"))
    check(f"account {label}: password sign-in", ok, f"HTTP {status}")
    return body["access_token"] if ok else None


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def short(i) -> str:
    return str(i)[:8]


def main() -> int:
    if not (API and SUPA and KEY):
        print("set API_BASE, SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY (see the module docstring)")
        return 2
    s, _, _ = http("GET", f"{API}/ready")
    check("API ready over HTTPS (certificate verified)", s == 200, f"HTTP {s}")
    for name, hdr in (("no token", {}), ("garbage token", auth("not.a.token"))):
        s, _, _ = http("GET", f"{API}/v1/documents", hdr)
        check(f"documents list rejects {name}", s == 401, f"HTTP {s}")

    ta, tb = sign_in("A"), sign_in("B")
    if not (ta and tb):
        return 1
    docs = {}
    for label, tok in (("A", ta), ("B", tb)):
        s, body, _ = http("GET", f"{API}/v1/documents?limit=100", auth(tok))
        items = (body or {}).get("items", body if isinstance(body, list) else []) if s == 200 else []
        check(f"account {label}: lists its own documents", s == 200, f"HTTP {s}, {len(items)} document(s)")
        docs[label] = items
    ids_a, ids_b = {d["id"] for d in docs["A"]}, {d["id"] for d in docs["B"]}
    check("document lists do not overlap", not (ids_a & ids_b))

    for owner, other, tok_owner, tok_other in (("A", "B", ta, tb), ("B", "A", tb, ta)):
        for d in docs[owner][:3]:                       # read-only probes of someone else's records
            did = d["id"]
            s, _, _ = http("GET", f"{API}/v1/documents/{did}", auth(tok_other))
            check(f"account {other} cannot read {owner}'s document {short(did)}", s == 404, f"HTTP {s}")
            s, _, _ = http("GET", f"{API}/v1/documents/{did}/file", auth(tok_other))
            check(f"account {other} gets no file link for {owner}'s document {short(did)}", s == 404, f"HTTP {s}")
            s, detail, _ = http("GET", f"{API}/v1/documents/{did}", auth(tok_owner))
            for key, route, label in (("jobs", "jobs", "job"), ("analyses", "analyses", "analysis")):
                items = (detail or {}).get(key) or []
                if items:
                    ref = items[0]["id"]
                    s2, _, _ = http("GET", f"{API}/v1/{route}/{ref}", auth(tok_other))
                    check(f"account {other} cannot read {owner}'s {label} {short(ref)}", s2 == 404, f"HTTP {s2}")

    if ORIGIN:
        for origin, allowed in ((ORIGIN, True), ("https://evil.example", False)):
            s, _, h = http("OPTIONS", f"{API}/health", {"Origin": origin, "Access-Control-Request-Method": "GET"})
            got = {k.lower(): v for k, v in h.items()}.get("access-control-allow-origin")
            check(f"CORS preflight from {origin}", (s == 200 and got == origin) if allowed else (got is None), f"HTTP {s}")

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
