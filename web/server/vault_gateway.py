#!/usr/bin/env python3
"""Kadena Quantum Vault devnet test page: gateway.

Serves the page and a small, fixed set of actions against the devnet node.
It listens on 127.0.0.1 only; the web server in front adds HTTPS and the
password. It never runs Pact code that came from the browser: it builds
every call itself from checked values.

Gas is paid by the devnet's public test account (sender00). Devnet only:
it refuses to start on any network other than "development".

Needs Python 3 with PyNaCl.
"""
import base64, hashlib, json, os, re, sys, threading, time, urllib.error, urllib.request
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import nacl.signing

NODE_URL = os.environ.get("VAULT_PAGE_NODE", "http://localhost:8080")
NET = "development"
CHAIN = os.environ.get("VAULT_PAGE_CHAIN", "0")
MODULE = os.environ.get("VAULT_PAGE_MODULE", "free.quantum-vault-v2")
HOST = "127.0.0.1"
PORT = int(os.environ.get("VAULT_PAGE_PORT", "4071"))
SITE = os.environ.get("VAULT_PAGE_SITE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site"))
POLL_SECONDS = float(os.environ.get("VAULT_PAGE_POLL", "2"))
MAX_DEPOSIT = Decimal(os.environ.get("VAULT_PAGE_MAX_DEPOSIT", "10"))
MAX_SENDS_PER_HOUR = int(os.environ.get("VAULT_PAGE_MAX_SENDS", "120"))            # everyone together
MAX_SENDS_PER_VISITOR = int(os.environ.get("VAULT_PAGE_MAX_SENDS_VISITOR", "20"))   # one address, per hour
MAX_CALLS_PER_MINUTE = int(os.environ.get("VAULT_PAGE_MAX_CALLS", "120"))           # one address, any action
MAX_BODY = 20_000

# The page also shows the Kadena Nexus vault on mainnet. The gateway reads it (read only, one
# fixed call) so that the browser never has to talk to another host.
MAINNET_NODE = os.environ.get("VAULT_PAGE_MAINNET_NODE", "https://api.chainweb-community.org")
MAINNET_NET, MAINNET_CHAIN, MAINNET_MODULE = "mainnet01", "1", "free.quantum-vault-v2"
MAINNET_VAULT = "TTYzCLb1kLqA4LAKUJ5C09pW59DWTuW3q4VD8vlRJRo"
MAINNET_SECONDS = 60          # how long one answer is reused

SENDER = "sender00"
SENDER_PUB = "368820f80c324bbc7c2b0610688a7da43e39f91d118732671cd9c7500ff43cca"
SENDER_SEC = "251a920c403ae8c8f65f59142316af3c82b631fba46ddea92ee8c95035bd2898"
GAS_CAP = [{"name": "coin.GAS", "args": []}]

HASH_RE = re.compile(r"\A[A-Za-z0-9_-]{43}\Z")
K_RE = re.compile(r"\Ak:([0-9a-f]{64})\Z")
AMOUNT_RE = re.compile(r"\A\d{1,9}(\.\d{1,12})?\Z")
MODULE_RE = re.compile(r"\A[a-z0-9_-]+\.[a-z0-9-]+\Z")
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/kqv.js": ("kqv.js", "text/javascript; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
         "/mainnet.js": ("mainnet.js", "text/javascript; charset=utf-8"),
         "/bip39_english.txt": ("bip39_english.txt", "text/plain; charset=utf-8"),
         "/nexus-mark.png": ("nexus-mark.png", "image/png"),
         # The technical note. In production nginx serves this folder itself (it handles video
         # seeking); these entries are for running the gateway alone.
         "/technical/": ("technical/index.html", "text/html; charset=utf-8"),
         "/technical/page.js": ("technical/page.js", "text/javascript; charset=utf-8"),
         "/technical/poster.jpg": ("technical/poster.jpg", "image/jpeg"),
         "/technical/open-target.jpg": ("technical/open-target.jpg", "image/jpeg"),
         "/technical/og.png": ("technical/og.png", "image/png"),
         "/technical/signature-anatomy.png": ("technical/signature-anatomy.png", "image/png"),
         "/technical/kadena-quantum-vault-devnet-demo.mp4": ("technical/kadena-quantum-vault-devnet-demo.mp4", "video/mp4")}

API = f"{NODE_URL.rstrip('/')}/chainweb/0.0/{NET}/chain/{CHAIN}/pact/api/v1"
SEND_LOCK, SEND_TIMES = threading.Lock(), []
VISITOR = threading.local()                     # the address of the visitor this thread is serving
LIMIT_LOCK, CALLS, VISITOR_SENDS = threading.Lock(), {}, {}


def _count(table, key, window, limit):
    """Record one event for `key`; False if that is more than `limit` in `window` seconds."""
    now = time.time()
    with LIMIT_LOCK:
        if len(table) > 5000:                   # forget visitors with nothing recent
            for k in [k for k, v in table.items() if not v or now - v[-1] > window]:
                del table[k]
        times = [t for t in table.get(key, []) if now - t < window]
        if len(times) >= limit:
            table[key] = times
            return False
        times.append(now)
        table[key] = times
        return True


class Refused(Exception):
    """The request is not allowed or not well formed. Shown to the user."""


def post(path, body):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as err:
        raise Refused(f"the node refused the request: {err.read(600).decode(errors='replace')}")
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise Refused(f"the devnet node is not reachable: {err}")


def cmd_hash(cmd):
    return hashlib.blake2b(cmd.encode(), digest_size=32).digest()


def build(code, data, caps, gas_limit, signed=True):
    cmd = json.dumps({
        "networkId": NET, "payload": {"exec": {"code": code, "data": data}},
        "signers": [{"pubKey": SENDER_PUB, "clist": caps}] if signed else [],
        "meta": {"chainId": CHAIN, "sender": SENDER if signed else "", "gasLimit": gas_limit, "gasPrice": 0.00000001,
                 "ttl": 600, "creationTime": int(time.time()) - 30},
        "nonce": f"vault-page-{time.time()}"}, separators=(",", ":"))
    sigs = [{"sig": nacl.signing.SigningKey(bytes.fromhex(SENDER_SEC)).sign(cmd_hash(cmd)).signature.hex()}] if signed else []
    return {"hash": base64.urlsafe_b64encode(cmd_hash(cmd)).rstrip(b"=").decode(), "sigs": sigs, "cmd": cmd}


def read(code, data=None):
    res = post("/local?signatureVerification=false", build(code, data or {}, [], 150000, signed=False))["result"]
    return res["status"] == "success", res.get("data") if res["status"] == "success" else res.get("error")


def error_text(err):
    return (err.get("message") if isinstance(err, dict) else str(err)) or "failed"


def plain(value):
    if isinstance(value, dict) and set(value) <= {"decimal", "int"}:
        return str(value.get("decimal", value.get("int")))
    return value


def transact(code, data, caps):
    """Dry-run first; send only what the node would accept, with a tight gas limit; wait until mined."""
    reply = post("/local", build(code, data, caps, 150000))
    if reply["result"]["status"] != "success":
        raise Refused(error_text(reply["result"].get("error")))
    gas_limit = min(150000, int(int(reply.get("gas") or 2000) * 1.3) + 500)
    with SEND_LOCK:
        now = time.time()
        SEND_TIMES[:] = [t for t in SEND_TIMES if now - t < 3600]
        if len(SEND_TIMES) >= MAX_SENDS_PER_HOUR:
            raise Refused("this demo has sent its limit of transactions for the hour; try again later")
        if not _count(VISITOR_SENDS, getattr(VISITOR, "address", "?"), 3600, MAX_SENDS_PER_VISITOR):
            raise Refused("you have reached this demo's limit of transactions per hour; try again later")
        SEND_TIMES.append(now)
        signed = build(code, data, caps, gas_limit)
        post("/send", {"cmds": [signed]})
    for _ in range(90):
        mined = post("/poll", {"requestKeys": [signed["hash"]]}).get(signed["hash"])
        if mined:
            ok = mined["result"]["status"] == "success"
            return {"ok": ok, "result": plain(mined["result"].get("data")) if ok else error_text(mined["result"].get("error")),
                    "gas": mined.get("gas"), "gasLimit": gas_limit, "block": mined.get("metaData", {}).get("blockHeight"),
                    "requestKey": signed["hash"], "bytes": len(json.dumps(signed, separators=(",", ":")))}
        time.sleep(POLL_SECONDS)
    raise Refused("sent, but not mined in time; check the vault again in a minute")


def need(body, key, pattern, what):
    value = body.get(key)
    if not isinstance(value, str) or not pattern.match(value):
        raise Refused(f"{what} is missing or not well formed")
    return value


# ---------------------------------------------------------------- actions

def info(_):
    ok, height = read('(at "block-height" (chain-data))')
    return {"network": NET, "chain": CHAIN, "module": MODULE, "blockHeight": plain(height) if ok else None,
            "maxDeposit": str(MAX_DEPOSIT)}


MAINNET = {"at": 0.0, "value": None}
MAINNET_LOCK = threading.Lock()


def mainnet_read():
    code = (f'(let ((v ({MAINNET_MODULE}.get-vault "{MAINNET_VAULT}"))) '
            '{"balance": (coin.get-balance (at "account" v)), "counter": (at "counter" v), '
            '"height": (at "block-height" (chain-data))})')
    cmd = json.dumps({"networkId": MAINNET_NET, "payload": {"exec": {"code": code, "data": {}}}, "signers": [],
                      "meta": {"chainId": MAINNET_CHAIN, "sender": "", "gasLimit": 150000, "gasPrice": 0.00000001,
                               "ttl": 600, "creationTime": int(time.time()) - 30},
                      "nonce": f"vault-page-{time.time()}"}, separators=(",", ":"))
    body = {"hash": base64.urlsafe_b64encode(cmd_hash(cmd)).rstrip(b"=").decode(), "sigs": [], "cmd": cmd}
    url = (f"{MAINNET_NODE.rstrip('/')}/chainweb/0.0/{MAINNET_NET}/chain/{MAINNET_CHAIN}/pact/api/v1/local"
           "?preflight=false&signatureVerification=false")
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        res = json.loads(resp.read())["result"]
    if res["status"] != "success":
        raise ValueError("mainnet read failed")
    data = res["data"]
    balance = Decimal(str(plain(data["balance"])))
    return {"balance": format(balance.normalize(), "f"), "keyNumber": int(plain(data["counter"])),
            "blockHeight": int(plain(data["height"])), "readAt": int(time.time())}


def mainnet(_):
    """The mainnet vault's balance and key number, read at most once a minute. If the mainnet node
    does not answer, the last good answer is returned marked stale, or nulls if there is none."""
    with MAINNET_LOCK:
        if time.time() - MAINNET["at"] >= MAINNET_SECONDS:
            MAINNET["at"] = time.time()
            try:
                MAINNET["value"] = mainnet_read()
            except Exception as err:
                sys.stderr.write(f"mainnet read failed: {err!r}\n")
                if MAINNET["value"]:
                    MAINNET["value"] = dict(MAINNET["value"], stale=True)
        value = MAINNET["value"] or {"balance": None, "keyNumber": None, "blockHeight": None, "readAt": None}
    return dict(value, network=MAINNET_NET, chain=MAINNET_CHAIN, module=MAINNET_MODULE, vault=MAINNET_VAULT)


def vault(body):
    vid = need(body, "vaultId", HASH_RE, "vault id")
    ok, state = read(f'({MODULE}.get-vault "{vid}")')
    if not ok:
        return {"exists": False}
    ok, bal = read(f'(coin.get-balance "{state["account"]}")')
    return {"exists": True, "account": state["account"], "counter": int(plain(state["counter"])),
            "fingerprint": state["fingerprint"], "salt": state["salt"], "balance": str(plain(bal)) if ok else "0"}


def create(body):
    salt, fp = need(body, "salt", HASH_RE, "salt"), need(body, "fingerprint", HASH_RE, "fingerprint")
    return transact(f'({MODULE}.create-vault "{salt}" "{fp}")', {}, GAS_CAP)


def deposit(body):
    vid, amount = need(body, "vaultId", HASH_RE, "vault id"), need(body, "amount", AMOUNT_RE, "amount")
    value = Decimal(amount)
    if not 0 < value <= MAX_DEPOSIT:
        raise Refused(f"deposits on this page are limited to {MAX_DEPOSIT} test KDA")
    ok, state = read(f'({MODULE}.get-vault "{vid}")')
    if not ok:
        raise Refused("no such vault")
    literal = amount if "." in amount else amount + ".0"
    as_number = float(amount)   # the capability argument is sent as a plain JSON number
    if Decimal(repr(as_number)) != value:
        raise Refused("use an amount with fewer digits")
    caps = GAS_CAP + [{"name": "coin.TRANSFER", "args": [SENDER, state["account"], as_number]}]
    return transact(f'({MODULE}.deposit "{vid}" "{SENDER}" {literal})', {}, caps)


def recipient_state(recipient):
    """Can a withdrawal pay this k: account? Three answers only, all decided inside Pact:
    "absent" (no such account yet: payable), "match" (exists with the guard its name
    stands for: payable), "mismatch" (exists with another guard: not payable).
    Anything else, including any failure of the lookup, is "unknown" and raises:
    the page must not sign on an unknown answer.
    """
    # The keyset is read OUTSIDE the try, so the only thing the try can turn into
    # "absent" is the missing row in the coin table.
    code = (f'(let ((expected (read-keyset "expected"))) (try "absent" '
            f'(if (= (at "guard" (coin.details "{recipient}")) expected) "match" "mismatch")))')
    ok, answer = read(code, {"expected": {"keys": [recipient[2:]], "pred": "keys-all"}})
    if not ok or answer not in ("absent", "match", "mismatch"):
        raise Refused("could not check the recipient account on the devnet; not signing")
    return {"exists": answer != "absent", "payable": answer != "mismatch"}


def recipient(body):
    return recipient_state(need(body, "recipient", K_RE, "recipient (a k: account)"))


def withdraw(body):
    vid = need(body, "vaultId", HASH_RE, "vault id")
    recipient = need(body, "recipient", K_RE, "recipient (a k: account)")
    amount = need(body, "amount", AMOUNT_RE, "amount")
    next_fp = need(body, "nextFingerprint", HASH_RE, "next fingerprint")
    signature = body.get("signature")
    if not (isinstance(signature, list) and len(signature) == 67
            and all(isinstance(x, str) and HASH_RE.match(x) for x in signature)):
        raise Refused("signature is missing or not well formed")
    code = (f'({MODULE}.withdraw (read-string "vault-id") (read-string "recipient") (read-keyset "recipient-guard") '
            '(read-decimal "amount") (read-string "next-fingerprint") (read-msg "signature"))')
    data = {"vault-id": vid, "recipient": recipient,
            "recipient-guard": {"keys": [K_RE.match(recipient).group(1)], "pred": "keys-all"},
            "amount": {"decimal": amount}, "next-fingerprint": next_fp, "signature": signature}
    return transact(code, data, GAS_CAP)


ACTIONS = {"/api/info": info, "/api/mainnet": mainnet, "/api/vault": vault, "/api/recipient": recipient, "/api/create": create, "/api/deposit": deposit, "/api/withdraw": withdraw}


class Handler(BaseHTTPRequestHandler):
    server_version = "vault-gateway"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), fmt % args))

    def reply(self, status, body, kind="application/json", open_to=None):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        if open_to:   # lets one other site of ours read this answer from the browser
            self.send_header("Access-Control-Allow-Origin", open_to)
            self.send_header("Vary", "Origin")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; "
                         "img-src 'self' data:; media-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.split("?")[0] == "/api/mainnet":   # read only and cached; kadena.ws shows the figure too
            return self.reply(200, mainnet({}), open_to="https://kadena.ws")
        found = FILES.get(self.path.split("?")[0])
        if not found:
            return self.reply(404, {"error": "not found"})
        with open(os.path.join(SITE, found[0]), "rb") as f:
            self.reply(200, f.read(), found[1])

    def do_POST(self):
        action = ACTIONS.get(self.path)
        if not action:
            return self.reply(404, {"error": "not found"})
        # nginx passes the visitor's address; the gateway itself only listens on 127.0.0.1
        VISITOR.address = (self.headers.get("X-Real-IP") or self.client_address[0])[:64]
        if not _count(CALLS, VISITOR.address, 60, MAX_CALLS_PER_MINUTE):
            return self.reply(429, {"error": "too many requests; slow down"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= MAX_BODY:
                raise Refused("request too large")
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise Refused("request is not well formed")
            self.reply(200, action(body))
        except Refused as err:
            self.reply(400, {"error": str(err)[:400]})
        except ValueError:
            self.reply(400, {"error": "request is not well formed"})
        except Exception as err:  # never show a stack trace to the browser
            self.log_message("error: %r", err)
            self.reply(500, {"error": "the gateway hit an unexpected error"})


def main():
    if not MODULE_RE.match(MODULE) or not CHAIN.isdigit():
        sys.exit("bad module name or chain id")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"vault gateway on http://{HOST}:{server.server_port} -> {NODE_URL} ({NET}, chain {CHAIN}, {MODULE})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
