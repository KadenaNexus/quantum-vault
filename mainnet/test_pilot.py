#!/usr/bin/env python3
"""Drive the mainnet pilot page in a real browser against a stand-in node and a
stand-in wallet. Nothing here touches a real network.

    PACT_BIN=/path/to/pact python3 mainnet/test_pilot.py

Needs Pact 5, PyNaCl, Playwright and Chrome. The stand-in node runs every
transaction in the real Pact program; the stand-in wallet signs with a throwaway key.
"""
import functools, hashlib, base64, json, os, re, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer, SimpleHTTPRequestHandler
from nacl.signing import SigningKey
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
PACT = os.environ.get("PACT_BIN", "pact")
COIN = os.path.join(ROOT, "tests", "deps", "coin")
KEY = SigningKey(hashlib.sha256(b"kqv pilot test wallet").digest())
PUB = KEY.verify_key.encode().hex()
ACCOUNT = "k:" + PUB
NETWORK, CHAIN = "testnet-standin", "1"
MINED, RESULTS, LOCK, SENT = [], {}, threading.Lock(), []


def lit(value):
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, dict) and "decimal" in value:
        return value["decimal"]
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
    setup = f"""
(env-gasmodel "table") (env-gaslimit 100000000)
(env-chain-data {{"chain-id": "{CHAIN}"}})
(begin-tx)
(load "{COIN}/fungible-v2.pact") (load "{COIN}/fungible-xchain-v1.pact") (load "{COIN}/coin-v5.pact")
(create-table coin.coin-table) (create-table coin.allocation-table)
(module standin G (defcap G () true) (defun ok () true))
(define-namespace "free" (create-user-guard (standin.ok)) (create-user-guard (standin.ok)))
(env-data {{"s": {{"keys": ["{PUB}"], "pred": "keys-all"}}}})
(test-capability (coin.COINBASE))
(coin.coinbase "{ACCOUNT}" (read-keyset "s") 100.0)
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
        return False, {"message": (" ".join(lines[:3]) if lines else "failed")[:400]}, None
    kind, raw = found.group(1).encode().decode("unicode_escape").split("|", 1)
    if kind == "string":
        data = raw
    else:
        try:
            data = json.loads(raw)
        except ValueError:
            data = raw
    return True, data, int(gas.group(1)) if gas else None


class Node(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "POST")

    def do_OPTIONS(self):
        self.send_response(200); self.cors(); self.send_header("Content-Length", "0"); self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert f"/{NETWORK}/chain/{CHAIN}/" in self.path, self.path
        path = self.path.split("/pact/api/v1")[1].split("?")[0]
        with LOCK:
            if path == "/local":
                cmd = json.loads(body["cmd"])
                details = re.fullmatch(r'\(coin\.details "(k:[0-9a-f]{64})"\)', cmd["payload"]["exec"]["code"])
                if details:
                    # The Pact program prints a guard as text; a real node answers with JSON. Rebuild that answer.
                    def ask(code):
                        return run(dict(cmd, payload={"exec": {"data": {}, "code": code}}))
                    ok, data, gas = ask(f'(coin.get-balance "{details.group(1)}")')
                    if ok:
                        _, guard_text, _ = ask(f'(format "{{}}" [(at "guard" (coin.details "{details.group(1)}"))])')
                        keys = re.findall(r"[0-9a-f]{64}", str(guard_text))
                        data = {"account": details.group(1), "balance": data, "guard": {"pred": "keys-all", "keys": keys}}
                elif cmd["payload"]["exec"]["code"] == '(describe-module "free.quantum-vault-v2")':
                    # answered the way the mainnet node was seen to answer on Dec 7, 2026
                    deployed = any("(module quantum-vault-v2 " in c["payload"]["exec"]["code"] for c in MINED)
                    ok, gas = deployed, 10
                    data = {"name": "free.quantum-vault-v2"} if deployed else {"message": "Cannot find module: free.quantum-vault-v2"}
                else:
                    ok, data, gas = run(cmd)
                reply = {"gas": gas, "result": {"status": "success", "data": data} if ok else {"status": "failure", "error": data}}
            elif path == "/send":
                signed = body["cmds"][0]
                cmd = json.loads(signed["cmd"])
                # what a real node checks before accepting: hash and signature
                assert base64.urlsafe_b64encode(hashlib.blake2b(signed["cmd"].encode(), digest_size=32).digest()).decode().rstrip("=") == signed["hash"]
                KEY.verify_key.verify(base64.urlsafe_b64decode(signed["hash"] + "="), bytes.fromhex(signed["sigs"][0]["sig"]))
                assert cmd["networkId"] == NETWORK and cmd["meta"]["chainId"] == CHAIN and cmd["meta"]["sender"] == ACCOUNT
                SENT.append(cmd)
                ok, data, gas = run(cmd)
                if ok:
                    MINED.append(cmd)
                RESULTS[signed["hash"]] = {"gas": gas, "metaData": {"blockHeight": 7000000 + len(RESULTS)},
                                           "result": {"status": "success", "data": data} if ok else {"status": "failure", "error": data}}
                reply = {"requestKeys": [signed["hash"]]}
            else:
                reply = {k: RESULTS[k] for k in body["requestKeys"] if k in RESULTS}
        raw = json.dumps(reply).encode()
        self.send_response(200); self.cors()
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw)))
        self.end_headers(); self.wfile.write(raw)


WALLET = {"reject_next": False, "tamper_next": False, "asked": []}


def wallet_request(arg):
    method = arg.get("method")
    if method == "kda_connect":
        return {"status": "success", "message": "Connected successfully", "account": {"chainId": "0", "account": ACCOUNT, "publicKey": PUB}}
    if method == "kda_requestQuickSign":
        item = arg["data"]["commandSigDatas"][0]
        WALLET["asked"].append(json.loads(item["cmd"]))
        if WALLET["reject_next"]:
            WALLET["reject_next"] = False
            return {"status": "fail", "message": "Rejected by user"}
        cmd = item["cmd"]
        if WALLET["tamper_next"]:
            WALLET["tamper_next"] = False
            cmd = cmd.replace('"ttl":900', '"ttl":901')
        digest = hashlib.blake2b(cmd.encode(), digest_size=32).digest()
        return {"status": "success", "responses": [{
            "commandSigData": {"cmd": cmd, "sigs": [{"pubKey": PUB, "sig": KEY.sign(digest).signature.hex()}]},
            "outcome": {"result": "success", "hash": base64.urlsafe_b64encode(digest).decode().rstrip("=")}}]}
    return {"status": "fail", "message": "unknown method"}


CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append(ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"  [{detail}]"))


def main():
    node = ThreadingHTTPServer(("127.0.0.1", 0), Node)
    threading.Thread(target=node.serve_forever, daemon=True).start()

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    site = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=HERE))
    threading.Thread(target=site.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{site.server_port}/index.html?node=http://127.0.0.1:{node.server_port}&network={NETWORK}&chain={CHAIN}"

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), args=["--no-sandbox"])
        ctx = browser.new_context()
        ctx.expose_function("__walletRequest", wallet_request)
        ctx.add_init_script("window.kadena = { isKadena: true, request: (a) => window.__walletRequest(a) };")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        text = lambda sel: page.inner_text(sel)

        def wait_state(sel, pattern, timeout=40000):
            try:
                page.wait_for_function("([s, p]) => new RegExp(p).test(document.querySelector(s).textContent)", arg=[sel, pattern], timeout=timeout)
            except Exception:
                print("    (timed out waiting for", pattern, "in", sel, ")\n    states:", [page.inner_text(f"#s{i}") for i in range(1, 7)], "\n    log:", page.inner_text("#log")[-600:], errors)
                raise

        def clear(sel):
            page.evaluate("(s) => { document.querySelector(s).textContent = '(waiting)'; }", sel)

        check("the page shows the network, chain and contract it will use", NETWORK in text("#where") and "free.quantum-vault-v2" in text("#where"))
        check("nothing but Connect can be pressed at first", page.is_disabled("#deploy") and page.is_disabled("#create") and page.is_disabled("#deposit") and page.is_disabled("#withdraw"))

        clear("#s2"); page.click("#connect"); wait_state("#s2", "Not deployed|Already")
        check("connect: account and balance are read from the node", "100" in text("#s1") and ACCOUNT in text("#s1"), text("#s1"))
        check("connect: the contract is reported as not deployed", "Not deployed" in text("#s2"), text("#s2"))

        WALLET["reject_next"] = True
        clear("#s2"); page.click("#deploy"); wait_state("#s2", "Stopped")
        check("deploy: a rejection in the wallet stops and sends nothing", "did not sign" in text("#s2") and not SENT, text("#s2"))
        WALLET["tamper_next"] = True
        clear("#s2"); page.click("#deploy"); wait_state("#s2", "Stopped")
        check("deploy: a wallet answer with a changed transaction is refused, nothing sent", "different transaction" in text("#s2") and not SENT, text("#s2"))

        clear("#s2"); page.click("#deploy"); wait_state("#s2", "Deployed in block|Stopped")
        check("deploy: mined, and the contract reports this network and its own name", "Deployed in block" in text("#s2") and NETWORK in text("#s2"), text("#s2"))
        d = SENT[-1]
        check("deploy: the wallet key signs for gas only", d["signers"][0]["clist"] == [{"name": "coin.GAS", "args": []}])
        check("deploy: network id and namespace are in the transaction data", d["payload"]["exec"]["data"] == {"ns": "free", "network": NETWORK})
        check("deploy: gas limit follows the trial run, not the maximum", 1000 < d["meta"]["gasLimit"] < 60000, d["meta"]["gasLimit"])

        page.click("#newphrase"); page.wait_for_function("document.querySelector('#phrase').value.split(' ').length === 24")
        phrase = page.input_value("#phrase")
        check("keys: Use this phrase is blocked until the box is ticked", page.is_disabled("#usephrase"))
        page.check("#wrote"); clear("#s4"); page.click("#usephrase"); wait_state("#s4", "not on chain yet|on chain")
        check("keys: vault id shown, vault not on chain yet", "Vault id" in text("#s3") and "not on chain" in text("#s4"), text("#s4"))

        clear("#s4"); page.click("#create"); wait_state("#s4", "Vault created in block|Stopped")
        check("create vault: mined", "Vault created" in text("#s4"), text("#s4"))

        page.fill("#damount", "6"); clear("#s5"); page.click("#deposit"); wait_state("#s5", "Stopped")
        check("deposit: more than 5 KDA is refused by the page", "at most 5" in text("#s5"), text("#s5"))
        before = len(SENT)
        page.fill("#damount", "5"); clear("#s5"); page.click("#deposit"); wait_state("#s5", "Deposited|Stopped")
        check("deposit 5 KDA: mined, vault holds 5", "Deposited 5 KDA" in text("#s5") and "holds 5" in text("#s5"), text("#s5"))
        caps = SENT[-1]["signers"][0]["clist"] if len(SENT) > before else []
        check("deposit: the wallet key is limited to gas and this one transfer of 5.0",
              len(caps) == 2 and caps[1]["name"] == "coin.TRANSFER" and caps[1]["args"][0] == ACCOUNT and caps[1]["args"][2] == {"decimal": "5.0"}, caps)
        page.fill("#damount", "0.5"); clear("#s5"); page.click("#deposit"); wait_state("#s5", "Stopped")
        check("deposit: a second deposit that would pass 5 KDA is refused", "at most 5" in text("#s5"), text("#s5"))

        page.fill("#wamount", "9"); clear("#s6"); page.click("#withdraw"); wait_state("#s6", "Stopped")
        check("withdraw: more than the balance is refused before signing", "less than 9" in text("#s6") and "Nothing was signed" in text("#s6"), text("#s6"))
        page.fill("#wamount", "1"); clear("#s6"); page.click("#withdraw"); wait_state("#s6", "Withdrew|Stopped")
        check("withdrawal 0: 1 KDA out, vault moved to key 1 and holds 4", "one-time key 0" in text("#s6") and "key 1" in text("#s6") and "holds 4" in text("#s6"), text("#s6"))
        w = SENT[-1]
        check("withdrawal: the wallet key signs for gas only", w["signers"][0]["clist"] == [{"name": "coin.GAS", "args": []}])
        check("withdrawal: 67 signature values in the transaction", len(w["payload"]["exec"]["data"]["signature"]) == 67)
        clear("#s6"); page.click("#replay"); wait_state("#s6", "refused now|ACCEPT")
        check("the used signature is refused when tried again", "Good" in text("#s6"), text("#s6"))

        page.fill("#wamount", "1.5"); clear("#s6"); page.click("#withdraw"); wait_state("#s6", "Withdrew|Stopped")
        check("withdrawal 1: 1.5 KDA out with key 1, vault holds 2.5", "one-time key 1" in text("#s6") and "holds 2.5" in text("#s6"), text("#s6"))

        # A wallet rejection after the one-time signature was made: the same request must be sent later, never a new one.
        WALLET["reject_next"] = True
        page.fill("#wamount", "0.5"); clear("#s6"); page.click("#withdraw"); wait_state("#s6", "Stopped")
        check("withdrawal 2: wallet rejected after signing, nothing sent", "did not sign" in text("#s6"), text("#s6"))
        page.fill("#wamount", "0.7"); clear("#s6"); page.click("#withdraw"); wait_state("#s6", "Stopped")
        check("withdrawal 2: a different amount with the same key is refused", "already used for a different withdrawal" in text("#s6"), text("#s6"))
        page.fill("#wamount", "0.5"); clear("#s6"); page.click("#withdraw"); wait_state("#s6", "Withdrew|Stopped")
        check("withdrawal 2: the same request goes through, vault holds 2", "one-time key 2" in text("#s6") and "holds 2" in text("#s6"), text("#s6"))
        check("activity log says the earlier signature was reused", "signed before in this browser" in text("#log"))

        # Recovery: a fresh tab with only the phrase finds the vault and its state.
        page2 = ctx.new_page(); page2.goto(url)
        page2.click("#connect"); page2.wait_for_function("/Already deployed/.test(document.querySelector('#s2').textContent)", timeout=120000)
        page2.click("#havephrase"); page2.fill("#phrase", phrase); page2.check("#wrote"); page2.click("#usephrase")
        page2.wait_for_function("/holds/.test(document.querySelector('#s5').textContent)", timeout=120000)
        check("recovery: a new tab with the phrase finds the vault at key 3 with 2 KDA",
              "Next key number: 3" in page2.inner_text("#s4") and "holds 2" in page2.inner_text("#s5"), page2.inner_text("#vaultstate"))
        wrong = "abandon " * 23 + "art"
        page2.click("#havephrase"); page2.fill("#phrase", wrong); page2.check("#wrote"); page2.click("#usephrase")
        page2.wait_for_function("/not on chain yet/.test(document.querySelector('#s4').textContent)", timeout=120000)
        check("another phrase gives another vault (not this one)", "not created on chain yet" in page2.inner_text("#vaultstate"))
        check("no script errors in the page", not errors, errors)
        check("every transaction the wallet was asked to sign was for this network, chain and account",
              all(c["networkId"] == NETWORK and c["meta"]["chainId"] == CHAIN and c["meta"]["sender"] == ACCOUNT for c in WALLET["asked"]))
        browser.close()
    print(f"\n{sum(CHECKS)} of {len(CHECKS)} checks passed")
    sys.exit(0 if all(CHECKS) else 1)


if __name__ == "__main__":
    main()
