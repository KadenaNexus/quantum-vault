#!/usr/bin/env python3
"""Write vault_devnet.zip: the devnet run with everything it needs in one
file, for copying to the server without cloning the repository.
Run it there with: python3 vault_devnet.zip"""
import os, zipfile
here = os.path.dirname(os.path.abspath(__file__))
path = os.path.join(here, "vault_devnet.zip")
with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(os.path.join(here, "vault_devnet.py"), "__main__.py")
    z.write(os.path.join(here, "..", "signer", "kqv.py"), "kqv.py")
    z.write(os.path.join(here, "..", "signer", "bip39_english.txt"), "bip39_english.txt")
    z.write(os.path.join(here, "..", "pact", "quantum-vault-v2.pact"), "quantum-vault-v2.pact")
print(path)
