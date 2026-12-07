# Mainnet pilot – December 7, 2026

A small pilot of the vault on Kadena mainnet. One vault, 5 KDA, two withdrawals with two one-time keys. Experimental research; the contract has had no independent review.

## Transactions

Network `mainnet01`, chain 1, contract `free.quantum-vault-v2`. Gas price 0.000001 KDA.

| Step | Block | Gas | Request key |
|---|---|---|---|
| Deploy the contract | 7470400 | 12,638 | [`UD-RPDtLPJ3OPA4kg8Bq0Tb0kIg7nDGrUWc_5QMR3w4`](https://kadenascan.com/transactions/UD-RPDtLPJ3OPA4kg8Bq0Tb0kIg7nDGrUWc_5QMR3w4) |
| Create the vault | 7470415 | 213 | [`j6f4NXVrtXT1qyeJqoPCZKtyvn6SOEAmiOAPhTnjS0M`](https://kadenascan.com/transactions/j6f4NXVrtXT1qyeJqoPCZKtyvn6SOEAmiOAPhTnjS0M) |
| Deposit 5 KDA | 7470421 | 273 | [`fDzRyxAiFCff5ezd2wpkXNcKsottOi4QL0GsW1qia88`](https://kadenascan.com/transactions/fDzRyxAiFCff5ezd2wpkXNcKsottOi4QL0GsW1qia88) |
| Withdraw 1 KDA, one-time key 0 | 7470425 | 12,585 | [`imbgWh-mMMMw-7eUv4wLkWJtNXcGo4x9xwDxNvZGnBM`](https://kadenascan.com/transactions/imbgWh-mMMMw-7eUv4wLkWJtNXcGo4x9xwDxNvZGnBM) |
| Withdraw 1 KDA, one-time key 1 | 7470431 | 13,548 | [`tx7gkiRjunHr9QBNAWSa0ufxLl3TzJHKfmlluhyWkTk`](https://kadenascan.com/transactions/tx7gkiRjunHr9QBNAWSa0ufxLl3TzJHKfmlluhyWkTk) |

Total fees: 0.039 KDA.

## The contract on chain

- Module hash `AWjwOnxmPuzZb0vlF0ypTHov6H-osQBQMfOJoNKH-X4`.
- `(free.quantum-vault-v2.deployment)` returns version `kqv2`, network `mainnet01`, module `free.quantum-vault-v2`, domain `kqv2|mainnet01|free.quantum-vault-v2`.
- The code returned by `describe-module` is the module text of `pact/quantum-vault-v2.pact`, character for character.
- A trial run of loading the contract again is refused: "quantum-vault-v2 is locked and cannot be upgraded".

## The pilot vault

- Vault ID `TTYzCLb1kLqA4LAKUJ5C09pW59DWTuW3q4VD8vlRJRo`.
- Coin account `c:SrNf9A9Gx9ET4z_ypoQ3V-W1_zly36KAkFexjmW62Ys`, guarded by the capability `free.quantum-vault-v2.VAULT` for that vault ID.
- After the pilot: 3 KDA, counter 2, current key fingerprint `4aRW946a4CSOikq2Jt78zPI9VMlqVjuhrIk4CiEUELg`.

## What was observed

- Each withdrawal moved 1 KDA from the vault account to the recipient, emitted the contract's `WITHDRAWN` event, and moved the vault to its next key.
- The account that paid the gas signed with the `coin.GAS` capability only. The withdrawals were authorized by the one-time signatures in the transaction data.
- After withdrawal 0, a trial run of the same signed request was refused: "The next key must differ from the current key".
- The node's trial run predicted the mined gas within about 2 percent each time.
- Signing in the browser took 118 ms and 73 ms.
- Gas was in the same range as on the devnet (`docs/devnet-runs.md`).

## How it was run

Through the page in `mainnet/`, opened on the operator's own computer. For each step the page ran a trial on the node, asked the browser wallet to sign, checked that the wallet returned the same transaction with the right hash, checked the signed transaction on the node, and sent it. The recovery phrase was generated in the page and never left the browser tab.

## Limits

- No independent review of the contract or the signature construction yet.
- One vault, one operator, one browser, a few KDA.
- Recovery from the phrase in a fresh browser was tested against a stand-in node, not on mainnet.
- The account that pays gas, like every ordinary Kadena account, still uses an Ed25519 key. The pilot is about the vault's own spending rule.

## Open target

The pilot vault stays on mainnet as an open target: anyone may try to move the KDA without the recovery phrase. After the pilot, Kadena Nexus moved 2,000 KDA of its own funds into the vault (2,003 KDA on December 7, 2026) and plans to add more over time, to hold Kadena Nexus assets under a hash-based withdrawal rule while the design is open to review. That is a risk Kadena Nexus chose for its own funds, not a recommendation for others. Vault ID `TTYzCLb1kLqA4LAKUJ5C09pW59DWTuW3q4VD8vlRJRo`, account `c:SrNf9A9Gx9ET4z_ypoQ3V-W1_zly36KAkFexjmW62Ys`, salt `YznK78xgYgTXF0EnQOOwvNZ98GQGWBTZQErLhkTqBrc`, current key number 2, fingerprint `4aRW946a4CSOikq2Jt78zPI9VMlqVjuhrIk4CiEUELg`. The used signatures for keys 0 and 1 are in the two withdrawal transactions. Scope: this vault and this contract only. Findings, including partial ones, go to the repository's issues. The balance staying in place is not evidence of safety.
