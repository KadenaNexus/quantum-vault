#!/usr/bin/env python3
"""Pack the mainnet pilot page into one file that serves it on the machine it runs on.

    python3 mainnet/make_pilot_bundle.py      ->  mainnet/vault_mainnet_pilot.zip
    python3 vault_mainnet_pilot.zip           (serves on 127.0.0.1:8898 until Ctrl+C)

The page is plain files. The server only hands them out; it is reachable from the
same machine only, so open it through an SSH tunnel.
"""
import os, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = ["index.html", "pilot.js", "kqv.js", "bip39_english.txt", "contract.pact"]
MAIN = r'''#!/usr/bin/env python3
import functools, http.server, os, socket, sys, zipfile

PORT, DIR = 8898, "/root/quantum-vault-pilot-page"
FILES = %r

def main():
    os.makedirs(DIR, exist_ok=True)
    with zipfile.ZipFile(os.path.dirname(os.path.abspath(__file__))) as z:
        for name in FILES:
            with open(os.path.join(DIR, name), "wb") as f:
                f.write(z.read("site/" + name))
    probe = socket.socket()
    try:
        probe.bind(("127.0.0.1", PORT))
    except OSError:
        sys.exit(f"Port {PORT} is already in use. If an older copy of this page is running in another tab, stop it there with Ctrl+C and run this again.")
    finally:
        probe.close()

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            super().end_headers()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(Quiet, directory=DIR))
    print(f"[ok] pilot page files written to {DIR}")
    print(f"[ok] serving on this server only: http://127.0.0.1:{PORT}/")
    print()
    print("Leave this running. On your PC, in PowerShell, open the tunnel:")
    print(f"    ssh -N -L {PORT}:localhost:{PORT} root@2.31.199.223")
    print(f"Then open in Chrome:  http://localhost:{PORT}/")
    print()
    print("Stop the page with Ctrl+C when you are finished.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[ok] stopped")

main()
''' % (FILES,)

def main():
    out = os.path.join(HERE, "vault_mainnet_pilot.zip")
    with open(os.path.join(HERE, "contract.pact")) as a, open(os.path.join(HERE, "..", "pact", "quantum-vault-v2.pact")) as b:
        assert a.read() == b.read(), "mainnet/contract.pact differs from pact/quantum-vault-v2.pact"
    with open(os.path.join(HERE, "kqv.js")) as a, open(os.path.join(HERE, "..", "web", "site", "kqv.js")) as b:
        assert a.read() == b.read(), "mainnet/kqv.js differs from web/site/kqv.js"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("__main__.py", MAIN)
        for name in FILES:
            z.write(os.path.join(HERE, name), "site/" + name)
    print(out)

if __name__ == "__main__":
    main()
