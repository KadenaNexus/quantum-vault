#!/usr/bin/env python3
"""Run the packed devnet script against a stand-in node.

The stand-in answers the node's /local, /send and /poll calls by running the
Pact code in the real Pact program (REPL), replaying every earlier mined
transaction first. It is slow and simple, and it is only for catching
mistakes in vault_devnet.py before it is run on the server.

    PACT_BIN=/path/to/pact python3 devnet/test_vault_devnet.py

Needs Pact 5 and PyNaCl. Not a substitute for the real devnet run.
"""
import json, os, re, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
PACT = os.environ.get("PACT_BIN", "pact")
COIN = os.path.join(ROOT, "tests", "deps", "coin")
SENDER_PUB = "368820f80c324bbc7c2b0610688a7da43e39f91d118732671cd9c7500ff43cca"

MINED, RESULTS, LOCK = [], {}, threading.Lock()


def lit(value):
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, float):
        text = repr(value)
        return text if "." in text else text + ".0"
    return str(value)


def tx_block(cmd, final):
    payload, meta = cmd["payload"]["exec"], cmd["meta"]
    sigs = ", ".join(
        '{"key": "%s", "caps": [%s]}' % (s["pubKey"], " ".join(
            "(%s%s)" % (c["name"], "".join(" " + lit(a) for a in c["args"])) for c in s.get("clist", [])))
        for s in cmd["signers"])
    code = payload["code"]
    single = "(module " not in code
    out = [f"(env-data {json.dumps(payload['data'])})", f"(env-sigs [{sigs}])",
           f"(env-gaslimit {meta['gasLimit']})", "(env-gas 0)", "(begin-tx)"]
    if final and single:
        out.append(f'(let ((r {code})) (print (format "RESULT:{{}}|{{}}" [(typeof r) r])))')
    else:
        out.append(code)
        if final:
            out.append('(print "RESULT:string|Loaded")')
    if final:
        out.append('(print (format "GAS:{}" [(env-gas)]))')
    out.append("(commit-tx)")
    return "\n".join(out)


def run(cmd):
    """Returns (ok, data-or-error, gas)."""
    setup = f"""
(env-gasmodel "table") (env-gaslimit 100000000)
(env-chain-data {{"chain-id": "0"}})
(begin-tx)
(load "{COIN}/fungible-v2.pact") (load "{COIN}/fungible-xchain-v1.pact") (load "{COIN}/coin-v5.pact")
(create-table coin.coin-table) (create-table coin.allocation-table)
(module standin G (defcap G () true) (defun ok () true))
(define-namespace "free" (create-user-guard (standin.ok)) (create-user-guard (standin.ok)))
(env-data {{"s": {{"keys": ["{SENDER_PUB}"], "pred": "keys-all"}}}})
(test-capability (coin.COINBASE))
(coin.coinbase "sender00" (read-keyset "s") 1000.0)
(commit-tx)
"""
    script = setup + "\n".join(tx_block(c, False) for c in MINED) + "\n" + tx_block(cmd, True)
    with tempfile.NamedTemporaryFile("w", suffix=".repl", delete=False) as f:
        f.write(script)
    try:
        done = subprocess.run([PACT, f.name], capture_output=True, text=True, timeout=120)
    finally:
        os.unlink(f.name)
    text = done.stdout + done.stderr
    found = re.search(r'^"RESULT:(.*)"$', text, re.M)
    gas = re.search(r'^"GAS:(\d+)"$', text, re.M)
    if done.returncode != 0 or not found:
        lines = [x for x in text.splitlines() if x.strip() and "Load failed" not in x]
        return False, {"message": (lines[0] if lines else "failed")[:300]}, None
    kind, raw = found.group(1).encode().decode("unicode_escape").split("|", 1)
    if kind == "string":
        data = raw
    else:
        try:
            data = json.loads(raw)
        except ValueError:
            data = raw
    return True, data, int(gas.group(1)) if gas else None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        path = self.path.split("/pact/api/v1")[1].split("?")[0]
        with LOCK:
            if path == "/local":
                ok, data, gas = run(json.loads(body["cmd"]))
                reply = {"gas": gas, "result": {"status": "success", "data": data} if ok
                         else {"status": "failure", "error": data}}
            elif path == "/send":
                signed = body["cmds"][0]
                cmd = json.loads(signed["cmd"])
                ok, data, gas = run(cmd)
                if ok:
                    MINED.append(cmd)
                RESULTS[signed["hash"]] = {
                    "gas": gas, "metaData": {"blockHeight": 100 + len(RESULTS)},
                    "result": {"status": "success", "data": data} if ok else {"status": "failure", "error": data}}
                reply = {"requestKeys": [signed["hash"]]}
            else:
                reply = {k: RESULTS[k] for k in body["requestKeys"] if k in RESULTS}
        raw = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main():
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    subprocess.run([sys.executable, os.path.join(HERE, "make_bundle.py")], check=True, capture_output=True)
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, VAULT_DEVNET_NODE=f"http://127.0.0.1:{server.server_port}",
                   VAULT_DEVNET_RESULT=os.path.join(tmp, "result.json"), VAULT_DEVNET_DIR=tmp, VAULT_DEVNET_POLL="0.1")
        done = subprocess.run([sys.executable, os.path.join(HERE, "vault_devnet.zip")], env=env)
        with open(os.path.join(tmp, "result.json")) as f:
            result = json.load(f)
    server.shutdown()
    assert done.returncode == 0 and result["allPassed"], "the devnet script did not pass against the stand-in node"
    print("stand-in run ok")


if __name__ == "__main__":
    main()
