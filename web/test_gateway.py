#!/usr/bin/env python3
"""End-to-end test of the test page's gateway and browser signing code.

Starts the stand-in node (devnet/test_vault_devnet.py), deploys the contract
on it with the devnet script, starts the gateway against it and then drives
the gateway from Node with the same signing code the page uses.

    PACT_BIN=/path/to/pact python3 web/test_gateway.py

Needs Pact 5, PyNaCl and Node 18+.
"""
import json, os, subprocess, sys, tempfile, threading, time, urllib.request
from http.server import HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "devnet"))
import test_vault_devnet as standin  # noqa: E402


def main():
    node = HTTPServer(("127.0.0.1", 0), standin.Handler)
    threading.Thread(target=node.serve_forever, daemon=True).start()
    node_url = f"http://127.0.0.1:{node.server_port}"
    subprocess.run([sys.executable, os.path.join(HERE, "..", "devnet", "make_bundle.py")], check=True, capture_output=True)
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, VAULT_DEVNET_NODE=node_url, VAULT_DEVNET_RESULT=os.path.join(tmp, "r.json"),
                   VAULT_DEVNET_DIR=tmp, VAULT_DEVNET_POLL="0.1")
        subprocess.run([sys.executable, os.path.join(HERE, "..", "devnet", "vault_devnet.zip")], env=env, check=True,
                       capture_output=True)
    port = "4979"
    gateway = subprocess.Popen([sys.executable, os.path.join(HERE, "server", "vault_gateway.py")],
                               env=dict(os.environ, VAULT_PAGE_NODE=node_url, VAULT_PAGE_PORT=port, VAULT_PAGE_POLL="0.1",
                                        VAULT_PAGE_MAINNET_NODE="http://127.0.0.1:9"))   # nothing listens there
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2)
                break
            except OSError:
                time.sleep(0.2)
        # With no mainnet node in reach the page must get empty figures, not an error
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/mainnet", data=b"{}", headers={"Content-Type": "application/json"})
        answer = json.loads(urllib.request.urlopen(req, timeout=20).read())
        assert answer["balance"] is None and answer["keyNumber"] is None, answer
        assert answer["vault"] == "TTYzCLb1kLqA4LAKUJ5C09pW59DWTuW3q4VD8vlRJRo" and answer["network"] == "mainnet01", answer
        got = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/mainnet", timeout=20)
        assert got.headers["Access-Control-Allow-Origin"] == "https://kadena.ws" and json.loads(got.read())["balance"] is None
        print("mainnet figures: empty when the mainnet node is out of reach, readable by kadena.ws, ok")
        done = subprocess.run(["node", os.path.join(HERE, "test_page_flow.mjs")],
                              env=dict(os.environ, GATEWAY=f"http://127.0.0.1:{port}"))
    finally:
        gateway.terminate()
        node.shutdown()
    assert done.returncode == 0, "the page flow failed"
    print("gateway test ok")


if __name__ == "__main__":
    main()
