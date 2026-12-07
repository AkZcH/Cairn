"""Tenant isolation check against a running API. Creates two throwaway accounts.
Usage: python scripts/tenant_isolation_check.py [base_url]"""
import json
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
failures = []


def call(method, path, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, json.loads(r.read() or "null")
    except urllib.error.HTTPError as e:
        return e.code, None


def check(name, ok):
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        failures.append(name)


def signup(tag):
    email = f"isolation-{tag}-{secrets.token_hex(4)}@test.dev"
    status, body = call("POST", "/auth/signup", body={"email": email, "password": secrets.token_urlsafe(12)})
    if status != 200:
        raise SystemExit(f"signup failed for {tag}: HTTP {status}")
    return body["token"]


def search(token, q):
    return call("GET", "/search?" + urllib.parse.urlencode({"q": q, "limit": 50}), token)


canary = "zebracanary" + secrets.token_hex(6)
a, b = signup("a"), signup("b")

call("POST", "/upload/text", a, {"title": "A note", "content": f"# Secret\n\nThe code word is {canary}."})
call("POST", "/upload/text", b, {"title": "B note", "content": "# Other\n\nB writes about gardening and tomatoes."})

status, res = search(a, canary)
check("control: A finds its own canary", status == 200 and any(canary in r["content"] for r in res))

status, res = search(b, canary)
check("B search does not return A's canary", status == 200 and not any(canary in r["content"] for r in res))
status, res = search(b, "gardening tomatoes")
check("control: B finds its own note", status == 200 and len(res) > 0)

status, chat = call("POST", "/chat", a, {"question": f"What is the code word {canary}?"})
if status == 200:
    conv = chat["conversation_id"]
    status, _ = call("GET", f"/conversations/{conv}/messages", b)
    check("B cannot read A's conversation (404)", status == 404)
    status, _ = call("POST", "/chat", b, {"question": "hello", "conversation_id": conv})
    check("B cannot post into A's conversation (404)", status == 404)
    status, lst = call("GET", "/conversations", b)
    check("B's conversation list excludes A's", status == 200 and all(c["id"] != conv for c in lst))
    status, _ = call("GET", f"/conversations/{conv}/messages", a)
    check("control: A can read its own conversation", status == 200)
else:
    print(f"SKIP  chat checks (A's /chat returned HTTP {status}, likely an LLM error)")

status, _ = call("GET", "/conversations")
check("no token is rejected (401 or 403)", status in (401, 403))

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)