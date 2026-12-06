# Kadena Quantum Vault – review package

For an outside Pact reviewer. Prepared December 5, 2026. Research code, not audited, devnet only.

## 1. What we are asking

A review of one Pact module, `pact/quantum-vault.pact` (261 lines), before any mainnet pilot. The module is deployed **locked**: governance always fails, so a bug found later cannot be fixed. That is why the review comes first.

The useful output is any of: a way to move vault funds without a valid one-time signature, a way to make a vault unusable, a mismatch between the module and the rules in `docs/design-note.md`, or a Pact behavior we have assumed wrongly.

Estimated reading time: about one hour for the module and the design note.

## 2. What it is, in five lines

- A vault holds KDA in its own coin account, a `c:` principal guarded by a capability that only this module grants.
- The module grants that capability in one place: `withdraw`, after checking a Winternitz one-time signature (w = 16, 67 chains, Blake2b-256 through Pact's `hash`).
- The signature covers the chain id, vault id, key index, recipient, amount and the fingerprint of the next key.
- Each withdrawal replaces the stored key fingerprint with the next one. A key is used once.
- No keyset or Ed25519 signature is checked anywhere for moving vault funds. Anyone can submit a withdrawal and pay the gas.

It is meant as a bridge until the network's own post-quantum fork, and to complement that work.

## 3. What to read

| File | Why |
|---|---|
| `docs/design-note.md` | The exact formats: hash strings, digits, checksum, key derivation, limits |
| `pact/quantum-vault.pact` | The module under review |
| `tests/quantum-vault.repl` | Contract tests, using signatures made by the signing tool |
| `signer/kqv.py` | Reference signing tool (Python, standard library only) |

The web page and gateway under `web/` are a devnet demo and are not part of this review.

## 4. What has been checked so far

- Contract tests pass under Pact 5.4 (Kadena LLC release). With the signature check deliberately removed, 6 tests fail.
- The Python tool and the browser tool produce identical vault ids, fingerprints, digests and signatures on shared vectors, and the contract accepts them.
- Real run on a private devnet running Community Edition chainweb-node 3.2: 26 of 26 checks. Replay, changed amount, changed recipient and damaged signature were refused; an ordinary key could not spend the vault account ("Capability not acquired"); a second load of the module was refused.
- Measured there: deploy 12,154 gas; create 205; deposit 268; withdrawal 12,230–12,890 gas in a transaction of about 4.4 KB.

- An automated review (December 5, 2026) found no way to withdraw without a valid signature and no mismatch with the design note. Its findings were in the signing tool and tests and are fixed; see `docs/automated-review-2026-12-05.md`.

Not checked: any Pact newer than what chainweb-node 3.2 ships, several withdrawals in one block, withdrawal to a `w:`, `r:` or `c:` account, and any review by a person other than the author.

## 5. Specific questions

**Capabilities and the coin account**

1. `VAULT` has the body `true` and is only acquired by `with-capability` inside `withdraw`. Is there any way for code outside the module to bring it into scope, or to satisfy `(create-capability-guard (VAULT id))` another way?
2. `withdraw` calls `install-capability (coin.TRANSFER account recipient amount)` inside `with-capability (VAULT vault-id)` and then `coin.transfer-create`. Is that the right pattern on Pact 5.4.1 with the community capability fix, and can a caller pre-install or scope anything that changes its effect?
3. The key is retired (`update`) before the transfer. A failed transfer reverts the whole transaction. Is there any path, including defpacts or cross-chain steps started by a caller, where the update could persist without the transfer or the reverse?

**Hashing and encoding**

4. The module relies on `(hash <string>)` being Blake2b-256 of the UTF-8 bytes, returned as 43 unpadded base64url characters, and on `(str-to-int 64 <hash>)` being the big-endian value of the 32 bytes. Are both stable across Pact versions as consensus behavior?
5. `enforce-hash-string` uses `str-to-int 64` to reject non-base64url input. Newer Community Edition Pact changes the base64 library. If strictness on malformed or non-canonical strings differs between versions, can that matter here? Our reading: only values chosen by the vault owner pass through it, and hash outputs are always canonical.
6. Every hashed string is built with `concat` and `|` separators. Fields are fixed-length hash strings, base-10 integers, a numeric chain id and a principal account name. Do you see any way to make two different field sets produce the same string?

**The signature scheme**

7. Digits are taken least significant first, with a 3-digit checksum of `sum(15 - digit)`. Each step hash includes chain id, salt, key index, chain number and step number. Any flaw in the construction as written in `digits`, `chain-end` and `signature-fingerprint`?
8. `chain-end` uses `(drop d STEP_INDEXES)` so that a digit of 15 means zero steps. Signature elements are only length-checked (43 characters). Is anything gained by an attacker supplying non-hash strings as elements?

**Recipient handling**

9. The recipient must satisfy `is-principal`, and the guard is passed by the submitter, not signed. For a new account the coin contract forces the guard to match the name; for an existing account it uses the stored guard. Our tools therefore sign only to plain `k:` accounts. Should `withdraw` itself enforce `validate-principal`? Our concern: a signed withdrawal to an existing account whose stored guard differs could then never complete, which would strand the vault.
10. Can a third party make a correctly signed withdrawal fail forever (which would strand the vault, since the key must not sign anything else)? Our reading: no, because the balance cannot be reduced by others and the recipient guard is fixed by its name.

**Design**

11. The signed digest binds the chain id but not the module name. A second deployment of the same code on the same chain would accept the same signatures for a vault with the same salt and first fingerprint. Our reading: no funds at risk, because that vault's coin account is a different principal, and the signing tools derive different keys per network and module name. We plan to bind a deployment name (set at deploy time) in the mainnet candidate. Is a `defconst` read from the deploy transaction's data the right way to do that?
12. The module only rejects a next key equal to the current one. Reusing an older key is prevented by the signing tool, not by the contract. Is it worth storing history on chain to prevent it?
13. The module is locked with `(enforce false ...)` in governance and lives in a namespace owned by an ordinary key. Anything that key could still do that affects the module or its table?

## 6. Known limits we already state publicly

- A one-time key must never sign two different messages. The tools enforce this; the contract cannot.
- A signed withdrawal that fails must be resubmitted, not re-signed.
- Gas is paid by an ordinary account, which a quantum attacker could drain of gas money but not use to move vault funds.
- Funds are protected while inside the vault, not after they are withdrawn to an ordinary account.
- No recovery without the phrase.

## 7. How to run it

```
python3 signer/test_kqv.py                 # signing tool tests
pact tests/quantum-vault.repl              # contract tests (Pact 5)
node web/test_kqv_js.mjs                   # browser signing code against the same vectors
```

Findings can go to GitHub issues in this repository, or directly to Saudi.KDA (@KadenaSAUDI).
