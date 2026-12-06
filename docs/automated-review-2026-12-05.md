# Automated review of the vault, December 5, 2026

An independent automated review of the contract, design note, tests and signing tool, requested by Saudi.KDA before sending the module to a human reviewer. This note records each finding, whether we could confirm it, and what was done. It is not an audit.

## Verdict of the review

Keep it on the devnet for now. No way was found to withdraw from an honestly created vault without a valid one-time signature, and the contract matched the design note (digits, checksum, chain steps, fingerprint, digest, vault id, key rotation). The blocking problems were in the signing tool, not in the contract.

## Findings

| ID | Severity | Finding | Confirmed? | Action |
|---|---|---|---|---|
| QV-01 | High | Two signing runs at the same moment could both decide a key is unused | The gap is real in the code. We could not make it happen in 30 rounds of 8 parallel runs | Fixed: the read, check and write now happen under a per-vault lock, with a private temporary file and a directory sync. Tests added |
| QV-02 | High | The tool could sign a recipient the chain can never pay (for example `k:abc` with a hand-given guard, or the vault's own account), using up the key | Reproduced | Fixed: the tools sign only to `k:` plus 64 lowercase hex. The hand-given guard option is removed. The test page also checks an existing recipient before signing |
| QV-03 | Medium | The same phrase gave the same keys on devnet and mainnet for the same chain number and module name | Confirmed by reading the code | Fixed: the network id is now part of key derivation in both tools. Vectors regenerated. Vaults derived before this change are no longer reachable from the same phrase (devnet test vaults only) |
| QV-04 | Medium | "The coin contract forces the guard to match the name" is only true for new accounts; an existing account uses its stored guard, and coin v5 allowed guard rotation | Confirmed for the bundled coin v5 test copy. Not checked against the mainnet coin contract | Design note corrected. Test page checks existing recipients before signing. The proposed contract change (enforce the guard match in `withdraw`) was **not** made: with it, a signed withdrawal to an account whose stored guard differs could never complete, which would strand the vault |
| QV-05 | Low | An amount with too many decimals could be rounded during the check | Reproduced | Fixed: amounts are read exactly from the digits typed, and written back in one fixed form |
| QV-06 | Note | The replay test passed for a different reason than its label; some failure tests accepted any failure; two claims in the design note were stronger than the evidence | Confirmed | Fixed: failure reasons are asserted, the replay is retried after a second key rotation (refused with "Invalid one-time signature"), a failed withdrawal is shown to leave balance and key unchanged, and the design note wording is toned down |

## Not changed, and why

- **The contract.** No finding required a contract change to stop theft. Two improvements were planned for the mainnet candidate, which needs a new deployment anyway because the module is locked. Both are done in `pact/quantum-vault-v2.pact` (December 6, 2026): the network id and module name are bound into every vault id, key fingerprint and withdrawal digest, and `check-withdrawal` is renamed `signature-valid`, with a description that says it checks the signature only.
- **Storing old fingerprints on chain.** The review agreed it would not help: the key index is already part of every hash, and it would not stop two messages at the same index.

## Still open before any mainnet pilot

- Review by a person. This automated review does not replace it.
- A cryptographic opinion on the 128-bit target for the complete scheme.
- Tests on a node matching mainnet: the exact coin contract version, capability behavior, a failed withdrawal in its own transaction, several withdrawals in one block.
- A fresh phrase for mainnet, and the module hash checked on chain before any deposit.

## Second round (same day, on PR #6)

The reviewer checked the fixes, confirmed the contract is byte-for-byte unchanged, ran the Python and JavaScript suites, and raised three more points. All three were confirmed and fixed.

| Severity | Finding | Confirmed? | Action |
|---|---|---|---|
| High | Two browser tabs could sign different withdrawals with the same key; an unreadable record was treated as empty | Reproduced with a new two-tab test on the real page: two distinct signatures reached the gateway | Fixed. The record moved from localStorage to IndexedDB, where an entry per (vault, key) can only be added once, and the signing step runs under a Web Lock. A first fix with a Web Lock around localStorage did **not** pass the test, because another tab can briefly read a stale copy of localStorage. If the record or the lock is unavailable, the page refuses to sign. `web/test_two_tabs.py` |
| Medium | The recipient check treated any failed lookup as "account absent, payable" | Confirmed | Fixed. The check is decided inside Pact with three answers only (absent, match, mismatch); anything else, including a node error, refuses. `web/test_recipient_check.py` |
| Low | `k:` + 64 hex + a trailing newline was accepted by the Python tool | Reproduced | Fixed: all patterns are anchored at the true end and use `fullmatch`. The same weakness existed in the gateway's patterns and is fixed there too |

Also done from the reviewer's remarks:

- A failed directory sync is now an error, so a signature is not shown when its record might not survive a crash (POSIX; Windows has no directory sync).
- The devnet script now sends a **validly signed** withdrawal for more than the vault holds, checks that key and balances are unchanged after the failure, tops up, and sends the same signed request again. On the stand-in node: 33 of 33 checks. On the real devnet the same evening: **33 of 33 checks** (see `docs/devnet-runs.md`). The failed withdrawal was mined as a failure with "Insufficient funds" (block 171476), the vault stayed on key 2 with balances unchanged, and after a 10 KDA top-up the same signed request succeeded (block 171480).

Limits that remain by design:

- The browser record and the command-line record are separate. Use one signer per vault.
- Neither can coordinate two computers or two browsers, or notice a restored old copy.
