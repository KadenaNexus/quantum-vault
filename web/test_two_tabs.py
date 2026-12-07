#!/usr/bin/env python3
"""Two browser tabs must not sign two different withdrawals with one key.

Opens the real page in two tabs of one browser profile, answers the API
calls itself (with the recipient lookup delayed, so both tabs are "in the
middle" at the same time), clicks "Sign and withdraw" in both with different
amounts, and checks that only one distinct signature reaches the gateway.

    python3 web/test_two_tabs.py

Needs Playwright for Python, Chrome and PyNaCl. No Pact and no node.
"""
import asyncio, json, os, subprocess, sys

from playwright.async_api import async_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "signer"))
import kqv  # noqa: E402

CHROME = os.environ.get("CHROME_BIN", "/usr/bin/google-chrome")
PORT = "4981"
PHRASE = " ".join(["abandon"] * 23 + ["art"])   # public test phrase
NET, CHAIN, MODULE = "development", "0", "free.quantum-vault-v2"


async def run():
    vault = kqv.Vault(PHRASE, NET, CHAIN, MODULE)
    state = {"exists": True, "account": "c:" + "v" * 43, "counter": 0, "fingerprint": vault.fingerprint(0),
             "salt": vault.salt, "balance": "5"}
    seen = []

    async def answer(route):
        name = route.request.url.rsplit("/", 1)[1]
        body = json.loads(route.request.post_data or "{}")
        if name == "info":
            out = {"network": NET, "chain": CHAIN, "module": MODULE, "blockHeight": 1, "maxDeposit": "10"}
        elif name == "vault":
            out = state
        elif name == "recipient":
            await asyncio.sleep(1.5)             # both tabs wait here together
            out = {"exists": False, "payable": True}
        elif name == "withdraw":
            seen.append(body)
            await asyncio.sleep(1.0)             # the chain has not moved yet
            out = {"ok": True, "result": "Withdrew", "gas": 1, "block": 2, "bytes": 1}
        else:
            out = {"error": "unexpected"}
        await route.fulfill(status=200, content_type="application/json", body=json.dumps(out))

    gateway = subprocess.Popen([sys.executable, os.path.join(HERE, "server", "vault_gateway.py")],
                               env=dict(os.environ, VAULT_PAGE_PORT=PORT), stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        await asyncio.sleep(1.5)
        async with async_playwright() as p:
            browser = await p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
            context = await browser.new_context(bypass_csp=True)   # the test injects script; the page itself does not need this
            await context.route("**/api/*", answer)
            tabs = []
            for amount in ("1", "2"):
                tab = await context.new_page()
                await tab.goto(f"http://127.0.0.1:{PORT}/")
                await tab.wait_for_function("document.getElementById('log').textContent.includes('Ready')")
                await tab.fill("#phrase", PHRASE)
                await tab.click("#open")
                await tab.wait_for_function("!document.getElementById('withdraw').disabled", timeout=20000)
                await tab.fill("#w-recipient", "k:" + "c" * 64)
                await tab.fill("#w-amount", amount)
                tabs.append(tab)
            # both clicks land before either tab has signed
            await asyncio.gather(*[tab.evaluate("document.getElementById('withdraw').click()") for tab in tabs])
            await asyncio.sleep(8)
            logs = [await tab.inner_text("#log") for tab in tabs]
            await browser.close()
    finally:
        gateway.terminate()

    signatures = {json.dumps(b["signature"]) for b in seen}
    print(f"withdraw requests that reached the gateway: {len(seen)}, distinct signatures: {len(signatures)}")
    for i, text in enumerate(logs):
        print(f"tab {i + 1}: " + " // ".join(text.splitlines()[:4]))
    assert len(seen) >= 1, "no withdrawal reached the gateway"
    assert len(signatures) == 1, "two different signatures were made with the same one-time key"
    assert sum("already signed" in text for text in logs) == 1, "the other tab should have refused"
    print("two-tab test ok")


if __name__ == "__main__":
    asyncio.run(run())
