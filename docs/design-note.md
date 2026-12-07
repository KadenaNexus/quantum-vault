# Kadena Quantum Vault – design note (kqv2)

Nexus Research study. Version kqv2, December 6, 2026: the network id and the module name are now part of every vault id, key fingerprint and withdrawal digest (section 9). Version kqv1 is the one recorded on the devnet on December 5; see `docs/devnet-runs.md`. Not audited. Devnet first.

## 1. What it is

A vault contract on Kadena where KDA can leave only with a hash-based one-time signature, checked inside a Pact contract. No Ed25519 key can move vault funds, so a quantum computer that breaks Ed25519 cannot either. It needs no hard fork: Pact can already run the check.

It is a bridge. When the post-quantum fork arrives, holders move to native post-quantum accounts.

## 2. Settings

| Item | Value |
|---|---|
| Scheme | Winternitz one-time signature, with a domain-separated hash at every step |
| Hash | Blake2b-256, through Pact's built-in `hash` |
| Winternitz parameter | w = 16 (15 hash steps per chain) |
| Chains | 64 message + 3 checksum = 67 |
| Signature | 67 values of 32 bytes = 2,144 bytes (2,881 characters as base64url text) |
| Withdrawal request | about 3.6 KB of code and data |
| Verification work | about 505 hash steps on average, 990 at most, plus 2 (digest and fingerprint) |
| Public key on chain | one 43-character fingerprint per vault |
| Security target | about 128 bits against a quantum attacker (Grover on a 256-bit hash). This is a design target. It has not been confirmed by a cryptographic review of the complete scheme |

Gas in the Pact 5.4 REPL (table gas model): 12,117 for a first withdrawal to a new account and 11,797 for a second one, against a 150,000 limit per transaction. Devnet figures, which add the cost of transaction size, are a stage 3 task.

## 3. The one hash rule

Everything is built from one function, Pact's `hash` applied to a string:

```
PH(s) = base64url_unpadded( Blake2b-256( utf8(s) ) )      -> always 43 characters
```

Check value, from the Pact documentation: `PH("hello") = Mk3PAn3UowqTLEQfNlol6GsXPe-kuOWJSCU0cbgbcs8`.

Hash values are always handled as their 43-character text form, on chain and in the signing tool. The contract never sees raw bytes, so there is no byte-encoding step that could differ between the two sides. Numbers are written in base 10 with no padding. `|` is the separator; no field can contain it (hash strings are base64url, the chain id is a number, the recipient must be a principal account, a module name cannot contain it, and the network id given at deployment must not).

## 4. Exact formats

`chain` is the chain id as text, for example `1`. `n` is the vault's counter: the number of withdrawals completed, which is also the index of the current key.

`network` is the network id fixed in the module at deployment, for example `mainnet01`. `module` is the module's full name, for example `free.quantum-vault-v2`.

```
domain           = "kqv2|" network "|" module
prefix(n)        = "kqv2|" chain "|" salt "|" n "|"

step(n, i, j, x) = PH( prefix(n) i "|" j "|" x )          chain i = 0..66, step j = 0..14
fingerprint(n)   = PH( domain "|" prefix(n) "pk|" end_0 end_1 ... end_66 )
vault id         = PH( domain "|vault|" chain "|" salt "|" fingerprint(0) )
digest           = PH( domain "|withdraw|" chain "|" vault-id "|" n "|" recipient "|" units "|" next-fingerprint )
```

- `units` is the amount in the smallest KDA unit (amount × 10^12) as a whole number. This avoids any question about how decimals are printed.
- `end_i` is the last value of chain i: the secret start value walked through all 15 steps.

**Digits.** Read the digest as a 256-bit number m. Message digit k (k = 0..63) is `(m >> 4k) & 15`. The checksum is `c = sum of (15 - digit)` over the 64 message digits (at most 960), written as three more digits: `c & 15`, `(c >> 4) & 15`, `(c >> 8) & 15`.

**Signing.** For each chain i with digit d, the signature element is the secret start value walked d steps (steps 0 to d-1).

**Verifying.** For each chain i with digit d, walk the signature element through steps d to 14. Hash the 67 results into a fingerprint. Accept only if it equals the vault's stored fingerprint.

The checksum is what stops forgery: to raise any message digit an attacker would have to lower a checksum digit, which means walking a chain backward.

Each step hash includes the chain id, the salt, the key index, the chain number and the step number. The domain is left out of the step hashes on purpose: a withdrawal computes several hundred of them, and a longer input to each one raised gas by about half in our tests. The domain is bound once per key (the fingerprint), once per vault (its id) and once per withdrawal (the digest). No two hash steps anywhere share an input format. The intent is to stop an attacker from working on many vaults, keys or chains at once; how much this gains is a question for a cryptographic review.

## 5. Contract behavior

Module `quantum-vault-v2`, three state-changing functions:

- `create-vault salt fingerprint` – registers a vault. Anyone can call it. The vault id is derived from the two inputs, so nobody can register your vault with a different key.
- `deposit vault-id sender amount` – ordinary KDA transfer into the vault's own coin account. That account is a `c:` principal guarded by a capability that only this module can grant.
- `withdraw vault-id recipient recipient-guard amount next-fingerprint signature` – checks the one-time signature over the digest, replaces the stored fingerprint with `next-fingerprint`, adds 1 to the counter, then transfers.

Points that matter:

- **No signer is required on `withdraw`.** Anyone can submit it and pay gas. The signature fixes the network, module, chain, vault, key index, recipient, amount and next key, so a submitter, a miner or a quantum attacker watching the mempool can change nothing.
- **Recipient must be a principal account** (`k:`, `w:`, `r:`, `c:`). The guard is passed by whoever submits the withdrawal and is not signed. For an account that does not exist yet, the coin contract forces the guard to match the name. For an account that already exists, the coin contract uses the guard already stored for it. Either way the funds go to the signed account name.
- **The tools are stricter than the contract.** They only sign withdrawals to plain `k:` accounts (k: plus 64 lowercase hex characters), because a signed name that the chain can never pay would use up the key for nothing. The test page also checks, before signing, that an existing recipient account has the guard its name stands for.
- **Replay is impossible:** after a withdrawal the counter and the stored fingerprint have changed.
- **The contract is locked.** Governance always fails, so there is no upgrade and no admin. An Ed25519 admin key would be exactly the weakness the vault exists to remove. The cost: a bug cannot be fixed. Review comes before real funds.
- **Each vault has its own coin account**, so the vault balance is simply that account's balance. There is no pooled ledger to get wrong.

## 6. Keys and the recovery phrase (signing tool only)

- Phrase: 24 words, standard BIP39 list and checksum (256 bits).
- Seed: the standard BIP39 seed (PBKDF2-HMAC-SHA512, 2,048 rounds).
- `secret = PH("kqv2|secret|" seed "|" network "|" chain "|" module "|" vault-number)`
- `salt = PH("kqv2|salt|" secret)` – public.
- Start value of chain i of key n: `PH("kqv2|sk|" secret "|" n "|" i)`.

The network id (for example `mainnet01` or `development`), the chain id, the full module name and a vault number are part of the derivation. One phrase therefore gives different keys on every network, every chain and every deployment, so a one-time key can never end up signing in two places. A fresh phrase should still be used for mainnet.

## 7. Rules the user and the tool must keep

1. **One key, one message, ever.** If a key signs two different withdrawals, an attacker who sees both may be able to forge a third. The tool keeps a small state file, updates it under a lock so two runs at the same moment cannot both use a key, and refuses a second, different message for the same key. The test page keeps its own record in the browser's IndexedDB, where a key can only be recorded once across all tabs. Each record protects one computer or one browser. Neither can coordinate two devices, or notice a restored old copy. Use one signer per vault.
2. **A signed withdrawal must be completed.** If it fails on chain (for example, the vault holds too little), the fix is to top up and resubmit the same signed request. Signing a new one with that key is not safe. From stage 3 the tool will dry-run every request against the node before showing the signature.
3. **Restoring from the phrase on a new computer loses the state file.** The on-chain counter says which key is current, but not whether that key has already signed something that was never mined. Keep the state file with the phrase backup, or only restore when no request is outstanding.
4. **The phrase is the vault.** No recovery exists without it.

## 8. Honest limits

- Gas is paid by an ordinary account. A quantum attacker could at most make that account waste gas. Vault funds are not affected.
- The recipient of a withdrawal is usually an ordinary account, which is as exposed as any other. The vault protects funds while they are inside it.
- The namespace the module lives in is owned by an ordinary key. That key cannot change this module, but the namespace should be treated as untrusted for anything else.
- Transactions are larger and cost more gas than a normal transfer. This is for savings, not daily payments.
- Ordinary wallets cannot sign for the vault. It needs this tool, and later a web page.
- This is experimental research code with no outside review yet.

## 9. Bound to one network and one module

A Pact module cannot read the network id or its own name while it runs. In kqv1 the signed message therefore included the chain id only, and two deployments of the same code on chains with the same number would have accepted the same signatures for a vault with the same salt and first key. The tools already prevented that by deriving different keys per network and module.

kqv2 closes it in the contract as well. The deployment transaction carries `{"ns": ..., "network": ...}`; the module stores both as constants (`NETWORK`, `MODULE_NAME`, `DOMAIN`) and starts every vault id, key fingerprint and withdrawal digest with `DOMAIN`. The read-only function `deployment` returns the stored values.

Two things follow:

- The values are given by whoever deploys and cannot be corrected afterwards, because the module is locked. Check `deployment` right after deploying. A wrong network id would not let anyone take funds; it would mean the tools, which use the real network id, never agree with the contract, so no vault could be used.
- The contract tests deploy the same source under a second module name and for a second network, register a vault there with the same salt and first key, and show that the vault id differs and that a signature accepted by the first deployment is refused.

## 10. Comparison point

Kaspa developer Michael Sutton published an experimental vault on December 2, 2026 using the same family of signature (15 hash steps × 64 chains, BLAKE3, 2,080-byte signatures, a fixed digit sum in place of checksum chains). An opt-in Winternitz vault for Solana by Dean Little dates from January 2025. It relies on new Kaspa covenant features. The Kadena version runs on Pact as it exists today. Other chains have similar vault designs, so this work is described as "can be built on Kadena today", never as a first.

## 11. Open questions for review

1. Gas per withdrawal on the devnet, and how many fit in a block.
2. Whether per-step domain separation is worth its gas compared with a plain hash chain.
3. Whether to add a withdrawal delay and a cancel key (Safe Vault idea) in a later version.
4. Outside Pact review before any mainnet pilot.
