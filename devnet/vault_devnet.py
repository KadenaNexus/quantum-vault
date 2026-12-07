#!/usr/bin/env python3
"""Kadena Quantum Vault - first run on the Nexus devnet (stage 3).

Run on the devnet server:
    python3 vault_devnet.zip          (the packed copy made by make_bundle.py)

What it does, in order:
  1. checks the node answers and that its hashing matches the signing tool
  2. deploys the vault contract free.quantum-vault-v2 (once), and shows that
     loading it a second time is refused
  3. makes a new throwaway vault from a fresh recovery phrase
  4. deposits 5 test KDA
  5. shows that ordinary keys cannot spend the vault's account
  6. dry-runs: the real withdrawal is accepted, a changed one is refused
  7. withdrawal 1 (key 0), then a replay of it, then withdrawal 2 (key 1)
     then a validly signed withdrawal that fails for lack of funds: nothing
     changes, and after a top-up the same signed request succeeds
  8. reports gas, transaction size and how many withdrawals fit in a block

Keys: only the devnet's public test account (sender00) and throwaway keys.
Nothing here touches mainnet or any real money.

Needs Python 3 with PyNaCl (already on the devnet server).
"""
import base64, hashlib, json, os, sys, time, urllib.error, urllib.request, zipfile
from decimal import Decimal

import nacl.signing

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "signer"))
sys.path.insert(0, HERE)
import kqv  # noqa: E402

NODE_URL = os.environ.get("VAULT_DEVNET_NODE", "http://localhost:8080")
NET = os.environ.get("VAULT_DEVNET_NET", "development")
CHAIN = os.environ.get("VAULT_DEVNET_CHAIN", "0")
NS = "free"
MODULE_NAME = "quantum-vault-v2"  # fixed: the contract carries its own name in every signature
MODULE = f"{NS}.{MODULE_NAME}"
OUT_DIR = os.environ.get("VAULT_DEVNET_DIR", "/root/quantum-vault-devnet")
RESULT_FILE = os.environ.get("VAULT_DEVNET_RESULT", "/root/quantum-vault-devnet-result.json")
POLL_SECONDS = float(os.environ.get("VAULT_DEVNET_POLL", "3"))
BLOCK_GAS_LIMIT = int(os.environ.get("VAULT_DEVNET_BLOCK_GAS", "150000"))

SENDER = "sender00"
SENDER_PUB = "368820f80c324bbc7c2b0610688a7da43e39f91d118732671cd9c7500ff43cca"
SENDER_SEC = "251a920c403ae8c8f65f59142316af3c82b631fba46ddea92ee8c95035bd2898"
GAS_CAP = [{"name": "coin.GAS", "args": []}]
GAS_PAYER = (SENDER_PUB, SENDER_SEC, GAS_CAP)
DEPLOY_DATA = {"ns": NS, "network": NET}

API = f"{NODE_URL.rstrip('/')}/chainweb/0.0/{NET}/chain/{CHAIN}/pact/api/v1"
RESULTS, FACTS = [], {}


# ------------------------------------------------------------------ node

def post(path, body):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as err:
        raise RuntimeError(f"HTTP {err.code} from {path}: {err.read(2000).decode(errors='replace')[:400]}")
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise RuntimeError(f"node not reachable at {NODE_URL}: {err}")


def cmd_hash(cmd):
    return hashlib.blake2b(cmd.encode(), digest_size=32).digest()


def envelope(cmd, signers):
    sigs = [{"sig": nacl.signing.SigningKey(bytes.fromhex(sec)).sign(cmd_hash(cmd)).signature.hex()}
            for _, sec, _ in signers]
    return {"hash": base64.urlsafe_b64encode(cmd_hash(cmd)).rstrip(b"=").decode(), "sigs": sigs, "cmd": cmd}


def command(code, data, signers, gas_limit, sender=SENDER):
    return json.dumps({
        "networkId": NET, "payload": {"exec": {"code": code, "data": data}},
        "signers": [{"pubKey": p, "clist": c} for p, _, c in signers],
        "meta": {"chainId": CHAIN, "sender": sender, "gasLimit": gas_limit, "gasPrice": 0.00000001,
                 "ttl": 600, "creationTime": int(time.time()) - 30},
        "nonce": f"vault-devnet-{time.time()}"}, separators=(",", ":"))


def record(label, ok, detail=""):
    RESULTS.append({"name": label, "pass": bool(ok)})
    print(f"[{'PASS' if ok else 'FAIL'}] {label}{': ' + str(detail)[:260] if detail else ''}", flush=True)
    return ok


def read(code, data=None):
    """Read-only /local call. Returns (ok, value-or-error)."""
    cmd = command(code, data or {}, [], 140000, sender="")
    res = post("/local?signatureVerification=false", envelope(cmd, []))["result"]
    return res["status"] == "success", res.get("data") if res["status"] == "success" else res.get("error")


def dry_run(code, data, signers=(GAS_PAYER,), gas_limit=100000):
    """Signed /local call: what the node would do, without sending."""
    cmd = command(code, data, list(signers), gas_limit)
    reply = post("/local", envelope(cmd, list(signers)))
    res = reply["result"]
    return res["status"] == "success", res.get("data") if res["status"] == "success" else res.get("error"), reply.get("gas")


def send(label, code, data, signers=(GAS_PAYER,), gas_limit=60000, want_failure=False):
    """Send and wait until mined. Returns the mined result, or None."""
    signers = list(signers)
    cmd = command(code, data, signers, gas_limit)
    signed = envelope(cmd, signers)
    try:
        post("/send", {"cmds": [signed]})
    except RuntimeError as err:
        record(label, want_failure, f"not accepted by the node: {err}")
        return None
    for _ in range(100):
        mined = post("/poll", {"requestKeys": [signed["hash"]]}).get(signed["hash"])
        if mined:
            ok = mined["result"]["status"] == "success"
            out = mined["result"].get("data") if ok else mined["result"].get("error")
            record(label, ok != want_failure,
                   f"{json.dumps(out)[:150]} (block {mined.get('metaData', {}).get('blockHeight')}, "
                   f"gas {mined.get('gas')}, {len(json.dumps(signed))} bytes)")
            mined["_bytes"] = len(json.dumps(signed, separators=(",", ":")))
            return mined
        time.sleep(POLL_SECONDS)
    record(label, False, "not mined in time")
    return None


def number(value) -> Decimal:
    if isinstance(value, dict):
        value = value.get("decimal", value.get("int"))
    return Decimal(str(value))


def balance(account) -> Decimal:
    ok, value = read(f'(coin.get-balance "{account}")')
    return number(value) if ok else Decimal(0)


def contract_text():
    packed = os.path.abspath(sys.argv[0])
    if zipfile.is_zipfile(packed):
        with zipfile.ZipFile(packed) as z:
            text = z.read("quantum-vault-v2.pact").decode()
    else:
        with open(os.path.join(HERE, "..", "pact", "quantum-vault-v2.pact")) as f:
            text = f.read()
    assert text.count(f"(module {MODULE_NAME} GOVERNANCE") == 1
    return text


def foreign_signature(vault, domain, counter, recipient, amount):
    """The vault's real keys signing the same withdrawal as another deployment
    would write it (other network or other module). This deployment must
    refuse it: its own digest starts with its own network and name."""
    digest = kqv.message_digest(domain, vault.chain_id, vault.vault_id, counter, recipient, amount,
                                vault.fingerprint(counter + 1))
    prefix = kqv.key_prefix(vault.chain_id, vault.salt, counter)
    ds = kqv.digits(digest)
    return [kqv.walk_to(prefix, i, vault._sk(counter, i), ds[i]) for i in range(kqv.CHAINS)]


def finish():
    passed = sum(1 for r in RESULTS if r["pass"])
    everything = passed == len(RESULTS) and bool(RESULTS)
    out = {"when": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "node": NODE_URL, "network": NET,
           "chain": CHAIN, "module": MODULE, "allPassed": everything, "checks": RESULTS, "facts": FACTS}
    try:
        with open(RESULT_FILE, "w") as f:
            json.dump(out, f, indent=1, default=str)
    except OSError as err:
        print(f"could not write {RESULT_FILE}: {err}")
    print()
    print("FACTS")
    for key, value in FACTS.items():
        print(f"  {key}: {value}")
    print()
    print(f"{passed} of {len(RESULTS)} checks passed. Result file: {RESULT_FILE}")
    print("ALL CHECKS PASSED" if everything else "SOME CHECKS FAILED - send this output back")
    return 0 if everything else 1


# ------------------------------------------------------------------- run

def main():
    print(f"Kadena Quantum Vault devnet run - node {NODE_URL}, network {NET}, chain {CHAIN}, module {MODULE}")
    kqv.selftest()

    # 1. node and hashing
    try:
        ok, value = read('(hash "hello")')
    except RuntimeError as err:
        record("the node answers", False, err)
        return finish()
    record("the node answers", ok, value)
    record("the node hashes like the signing tool", ok and value == kqv.PACT_HELLO, value)
    ok, value = read("(pact-version)")
    FACTS["pactVersion"] = value if ok else None
    ok, value = read('(at "chain-id" (chain-data))')
    if not record("the chain id is the one this run signs for", ok and value == CHAIN, value):
        return finish()

    # 2. deploy (once)
    ok, deployed = read(f'(at "hash" (describe-module "{MODULE}"))')
    if ok:
        record("vault contract already deployed", True, f"hash {deployed}")
    else:
        done = send(f"deploy the vault contract {MODULE}", contract_text(), DEPLOY_DATA, gas_limit=150000)
        if not done or done["result"]["status"] != "success":
            return finish()
        FACTS["deployGas"] = done.get("gas")
        ok, deployed = read(f'(at "hash" (describe-module "{MODULE}"))')
    FACTS["moduleHash"] = deployed
    send("loading the contract a second time is refused", contract_text(), DEPLOY_DATA,
         gas_limit=150000, want_failure=True)
    ok, dep = read(f"({MODULE}.deployment)")
    FACTS["deployment"] = dep if ok else None
    if not record("the contract carries this network and its own name",
                  ok and dep.get("network") == NET and dep.get("module") == MODULE
                  and dep.get("domain") == kqv.domain_of(NET, MODULE), dep):
        return finish()

    # 3. a new throwaway vault
    vault = kqv.Vault(kqv.new_phrase(), NET, CHAIN, MODULE)
    vid, fp0 = vault.vault_id, vault.fingerprint(0)
    ok, value = read(f'({MODULE}.vault-id-of "{vault.salt}" "{fp0}")')
    record("the contract derives the same vault id as the tool", ok and value == vid, value)
    made = send("create the vault", f'({MODULE}.create-vault "{vault.salt}" "{fp0}")', {}, gas_limit=10000)
    if not made or made["result"]["status"] != "success":
        return finish()
    FACTS["createGas"] = made.get("gas")
    account = made["result"]["data"]["account"]
    FACTS["vaultId"], FACTS["vaultAccount"] = vid, account
    send("creating the same vault again is refused", f'({MODULE}.create-vault "{vault.salt}" "{fp0}")', {},
         gas_limit=10000, want_failure=True)

    # 4. deposit
    funder = (SENDER_PUB, SENDER_SEC, GAS_CAP + [{"name": "coin.TRANSFER", "args": [SENDER, account, 5.0]}])
    dep = send("deposit 5 KDA into the vault", f'({MODULE}.deposit "{vid}" "{SENDER}" 5.0)', {}, [funder], gas_limit=10000)
    if not dep or dep["result"]["status"] != "success":
        return finish()
    FACTS["depositGas"] = dep.get("gas")
    record("the vault holds 5 KDA", balance(account) == Decimal(5), balance(account))

    # 5. ordinary keys cannot spend the vault's account
    thief = (SENDER_PUB, SENDER_SEC, GAS_CAP + [{"name": "coin.TRANSFER", "args": [account, SENDER, 1.0]}])
    ok, err, _ = dry_run(f'(coin.transfer "{account}" "{SENDER}" 1.0)', {}, [thief])
    record("an ordinary key cannot spend the vault's account", not ok, err)

    # 6. sign withdrawal 1 and dry-run it
    state_dir = os.path.join(OUT_DIR, "state")
    receiver = nacl.signing.SigningKey.generate().verify_key.encode().hex()
    recipient, guard = "k:" + receiver, {"keys": [receiver], "pred": "keys-all"}
    w0 = vault.sign(0, recipient, "1.5")
    kqv.record_signature(state_dir, vid, 0, w0["digest"])
    req0 = kqv.withdraw_request(MODULE, w0, guard)

    ok, value = read(f'({MODULE}.message-digest "{vid}" 0 "{recipient}" 1.5 "{w0["next-fingerprint"]}")')
    record("the contract computes the same digest as the tool", ok and value == w0["digest"], value)

    changed = json.loads(json.dumps(req0["data"]))
    changed["amount"] = {"decimal": "1.6"}
    ok, err, _ = dry_run(req0["code"], changed)
    record("dry run: a changed amount is refused", not ok, err)
    stolen = json.loads(json.dumps(req0["data"]))
    stolen["recipient"], stolen["recipient-guard"] = "k:" + SENDER_PUB, {"keys": [SENDER_PUB], "pred": "keys-all"}
    ok, err, _ = dry_run(req0["code"], stolen)
    record("dry run: a changed recipient is refused", not ok, err)
    damaged = json.loads(json.dumps(req0["data"]))
    damaged["signature"][7] = kqv.ph(damaged["signature"][7])
    ok, err, _ = dry_run(req0["code"], damaged)
    record("dry run: a damaged signature is refused", not ok, err)
    other_net = "mainnet01" if NET != "mainnet01" else "development"
    for label, domain in (("another network", kqv.domain_of(other_net, MODULE)),
                          ("another module name", kqv.domain_of(NET, f"{NS}.quantum-vault"))):
        foreign = json.loads(json.dumps(req0["data"]))
        foreign["signature"] = foreign_signature(vault, domain, 0, recipient, "1.5")
        ok, err, _ = dry_run(req0["code"], foreign)
        record(f"dry run: a signature written for {label} is refused", not ok, err)
    ok, value, gas = dry_run(req0["code"], req0["data"])
    if not record("dry run: the real withdrawal is accepted", ok, f"{value} (gas {gas})"):
        return finish()

    # 7. withdrawal 1, replay, withdrawal 2. The gas payer signs for gas only.
    one = send("withdrawal 1: 1.5 KDA with one-time key 0", req0["code"], req0["data"], gas_limit=100000)
    if not one or one["result"]["status"] != "success":
        return finish()
    FACTS["withdraw1Gas"], FACTS["withdraw1Bytes"] = one.get("gas"), one["_bytes"]
    record("the recipient received 1.5 KDA", balance(recipient) == Decimal("1.5"), balance(recipient))
    record("the vault holds 3.5 KDA", balance(account) == Decimal("3.5"), balance(account))
    ok, state = read(f'({MODULE}.get-vault "{vid}")')
    record("the vault moved to key 1",
           ok and number(state["counter"]) == 1 and state["fingerprint"] == vault.fingerprint(1), state)

    send("replaying withdrawal 1 is refused", req0["code"], req0["data"], gas_limit=100000, want_failure=True)
    record("the replay moved nothing", balance(account) == Decimal("3.5"), balance(account))

    w1 = vault.sign(1, recipient, "0.250000000001")
    kqv.record_signature(state_dir, vid, 1, w1["digest"])
    req1 = kqv.withdraw_request(MODULE, w1, guard)
    two = send("withdrawal 2: 0.250000000001 KDA with one-time key 1", req1["code"], req1["data"], gas_limit=100000)
    if two and two["result"]["status"] == "success":
        FACTS["withdraw2Gas"], FACTS["withdraw2Bytes"] = two.get("gas"), two["_bytes"]
        record("the recipient holds 1.750000000001 KDA", balance(recipient) == Decimal("1.750000000001"), balance(recipient))
        ok, state = read(f'({MODULE}.get-vault "{vid}")')
        record("the vault moved to key 2",
               ok and number(state["counter"]) == 2 and state["fingerprint"] == vault.fingerprint(2), state)

    # A VALID signed withdrawal whose transfer fails (the vault holds too little) must leave
    # the vault exactly as it was: same key, same balance. Then, after a top-up, the SAME
    # signed request goes through. This is the "top up and resend" rule on a real chain.
    if two and two["result"]["status"] == "success":
        before = balance(account)
        w2 = vault.sign(2, recipient, "10")
        kqv.record_signature(state_dir, vid, 2, w2["digest"])
        req2 = kqv.withdraw_request(MODULE, w2, guard)
        send("a validly signed withdrawal for more than the vault holds fails", req2["code"], req2["data"],
             gas_limit=20000, want_failure=True)
        ok, state = read(f'({MODULE}.get-vault "{vid}")')
        record("after that failure the vault is still on key 2",
               ok and number(state["counter"]) == 2 and state["fingerprint"] == vault.fingerprint(2), state)
        record("after that failure the balances are unchanged",
               balance(account) == before and balance(recipient) == Decimal("1.750000000001"),
               f"vault {balance(account)}, recipient {balance(recipient)}")
        top = (SENDER_PUB, SENDER_SEC, GAS_CAP + [{"name": "coin.TRANSFER", "args": [SENDER, account, 10.0]}])
        send("top up the vault with 10 KDA", f'({MODULE}.deposit "{vid}" "{SENDER}" 10.0)', {}, [top], gas_limit=10000)
        three = send("the SAME signed withdrawal now succeeds", req2["code"], req2["data"], gas_limit=20000)
        if three and three["result"]["status"] == "success":
            FACTS["withdraw3Gas"] = three.get("gas")
            ok, state = read(f'({MODULE}.get-vault "{vid}")')
            record("the vault moved to key 3",
                   ok and number(state["counter"]) == 3 and state["fingerprint"] == vault.fingerprint(3), state)
            record("the recipient holds 11.750000000001 KDA",
                   balance(recipient) == Decimal("11.750000000001"), balance(recipient))

    # the tool itself refuses to reuse a key
    try:
        kqv.record_signature(state_dir, vid, 1, "another-message")
        record("the tool refuses a second message for a used key", False)
    except kqv.VaultError:
        record("the tool refuses a second message for a used key", True)

    # 8. size and capacity
    FACTS["signatureBytes"] = kqv.CHAINS * 32
    gas = FACTS.get("withdraw2Gas") or FACTS.get("withdraw1Gas")
    if gas:
        FACTS["blockGasLimitAssumed"] = BLOCK_GAS_LIMIT
        FACTS["withdrawalsPerBlockByGas"] = BLOCK_GAS_LIMIT // int(gas)
    return finish()


if __name__ == "__main__":
    sys.exit(main())
