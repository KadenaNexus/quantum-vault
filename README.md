# Kadena Quantum Vault

A Kadena Nexus research study: a vault where KDA moves only with a quantum-safe, hash-based one-time signature, checked on-chain by a Pact contract. No hard fork needed.

**Status: live on Kadena mainnet and in use by Kadena Nexus for its own funds, and open to the public through the [Kuantum wallet](https://kuantumwallet.com/). No independent audit yet: use it at your own risk until an audit is done.** A small mainnet pilot ran on December 7, 2026 (one vault, 5 KDA): see `docs/mainnet-pilot.md`. The public demo runs on a private devnet.

- Live devnet demo: https://quantumvault.kadena.ws/
- Technical note with a recorded withdrawal: https://quantumvault.kadena.ws/technical/

It is meant as a bridge until Kadena's post-quantum fork, and complements that work.

## What is here

| Path | What |
|---|---|
| `docs/design-note.md` | Exact message format, hashing rules, sizes, limits |
| `pact/quantum-vault-v2.pact` | The vault contract (locked, no upgrades). Version kqv2: signatures are tied to one network and one module name |
| `tests/quantum-vault.repl` | Contract tests, including signatures made by the signing tool |
| `tests/vectors.repl` | Generated test signatures (public test phrase) |
| `tests/deps/coin/` | Coin contract copies used only by the tests (from kadena-io/pact-5, BSD-3-Clause, Kadena LLC) |
| `signer/kqv.py` | Signing tool (Python 3.9+, no extra packages) |
| `signer/test_kqv.py` | Signing tool tests |
| `signer/bip39_english.txt` | Standard BIP39 word list (MIT) |

## Run the tests

```
python3 signer/test_kqv.py          # signing tool
pact tests/quantum-vault.repl       # contract (needs Pact 5)
```

After changing any hashing rule, regenerate the vectors: `python3 signer/gen_vectors.py`.

## Signing tool

```
python3 signer/kqv.py selftest
python3 signer/kqv.py new-phrase
python3 signer/kqv.py init --network development --chain 1 --module <ns>.quantum-vault-v2
python3 signer/kqv.py sign --network development --chain 1 --module <ns>.quantum-vault-v2 \
    --counter 0 --recipient k:<public key> --amount 1.5 --out req.json
```

`sign` writes the Pact code and data for the withdrawal. Recipients must be plain `k:` accounts. Any account can submit it and pay the gas.

The tool remembers which keys have signed (in `~/.kqv/`) and refuses to sign a second, different withdrawal with the same key. That rule is what keeps a one-time signature safe. See the design note, section 7.

## Plan

1. Design note – done
2. Contract, tests, signing tool – done
3. Devnet run: gas, size, withdrawals per block – done, see `docs/devnet-runs.md`
4. Devnet test page – done, live at https://quantumvault.kadena.ws/
5. Outside review – open. Review package: `docs/review-package.md`. Review from Pact developers and cryptographers is welcome; please open an issue.
6. Small mainnet pilot – done on December 7, 2026, see `docs/mainnet-pilot.md`. Contract `free.quantum-vault-v2` on mainnet chain 1
7. Nexus Research write-up – technical note published

## Devnet run (stage 3)

`devnet/vault_devnet.py` deploys the contract on the Nexus devnet as `free.quantum-vault-v2`, creates a throwaway vault, deposits test KDA, makes two withdrawals and reports gas and size. It uses only the devnet's public test account and throwaway keys.

```
python3 devnet/make_bundle.py        # writes devnet/vault_devnet.zip
python3 vault_devnet.zip             # on the devnet server (needs PyNaCl)
```

Results are written to `/root/quantum-vault-devnet-result.json`.

`devnet/test_vault_devnet.py` runs the packed script against a stand-in node built on the Pact REPL (`PACT_BIN=/path/to/pact`).

## Devnet test page (stage 4)

A page for trying the vault in a browser, on the devnet only. It can be open to everyone or behind a password. The gateway limits how many transactions one visitor, and all visitors together, can send per hour.

| Path | What |
|---|---|
| `web/site/` | The page and the browser signing code (`kqv.js`, no dependencies) |
| `web/site/technical/` | Technical note with the recorded devnet withdrawal, served at `/technical/` |
| `web/server/vault_gateway.py` | Serves the page and a fixed set of devnet actions on 127.0.0.1; pays gas from the devnet test account. It also reads the Kadena Nexus vault on mainnet (balance and key number, read only, at most once a minute) for the top of the page |
| `web/site/mainnet.js` | Writes that live balance and key number over the vault picture |
| `web/deploy/setup_page.py` | Installer for the devnet server: service, password, HTTPS certificate, one nginx site |

```
node web/test_kqv_js.mjs                              # kqv.js gives the same signatures as the Python tool
PACT_BIN=/path/to/pact python3 web/test_gateway.py    # full flow against a stand-in node
python3 web/test_two_tabs.py                          # two tabs cannot sign with the same key (needs Playwright + Chrome)
python3 web/test_recipient_check.py                   # the recipient check refuses on any unclear answer
python3 web/deploy/make_page_bundle.py                # writes vault_page_setup.zip
python3 vault_page_setup.zip                          # on the server, as root
python3 vault_page_setup.zip --public                 # open to everyone, no password
python3 vault_page_setup.zip --private                # behind a password again
```

## Mainnet pilot page (stage 6)

| Path | What it is |
|---|---|
| `mainnet/index.html`, `mainnet/pilot.js` | A plain page for the pilot. It builds each transaction, tries it on the node, asks a browser wallet (eckoWALLET) to sign, checks the wallet's answer, then sends it. The vault is capped at 5 KDA |
| `mainnet/test_pilot.py` | Drives the page in Chrome against a stand-in node and wallet (31 checks) |
| `mainnet/make_pilot_bundle.py` | Packs the page into one file that serves it on 127.0.0.1 |

The gas-paying key signs for gas only, plus one exact transfer for the deposit. It never reaches the page.

## License

MIT, see `LICENSE`. Third-party files and their licenses are listed in `THIRD_PARTY.md`.
