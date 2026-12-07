#!/usr/bin/env python3
"""Write vault_page_setup.zip: the test page, its gateway and the installer in
one file, for copying to the devnet server. Run it there as root with:
    python3 vault_page_setup.zip"""
import os, zipfile
here = os.path.dirname(os.path.abspath(__file__))
web = os.path.join(here, "..")
path = os.path.join(here, "vault_page_setup.zip")
with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(os.path.join(here, "setup_page.py"), "__main__.py")
    for name in ("index.html", "app.js", "theme.js", "mainnet.js", "kqv.js", "bip39_english.txt", "nexus-mark.png"):
        z.write(os.path.join(web, "site", name), "site/" + name)
    for name in ("index.html", "page.js", "poster.jpg", "open-target.jpg", "og.png", "signature-anatomy.png", "kadena-quantum-vault-devnet-demo.mp4"):
        z.write(os.path.join(web, "site", "technical", name), "site/technical/" + name)
    z.write(os.path.join(web, "server", "vault_gateway.py"), "server/vault_gateway.py")
print(path)
