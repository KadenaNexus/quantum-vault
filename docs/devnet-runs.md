# Scripted runs on the private devnet

Both runs used `devnet/vault_devnet.py` on the Nexus devnet (network `development`, chain 0, Community Edition Chainweb Node 3.2), contract `free.quantum-vault`, module hash `kh847ZtS_Eg6Hqr5ja4W44mfHVJoy6mAEzlGdpPvyCg`. Figures are copied from the script's printed output.

## Run 1 – December 5, 2026: 26 of 26 checks

| Step | Block | Gas |
|---|---|---|
| Deploy the contract | 171077 | 12,154 |
| Second load refused ("locked and cannot be upgraded") | 171079 | – |
| Create vault | 171082 | 205 |
| Deposit 5 KDA | 171086 | 268 |
| Withdrawal 1 (1.5 KDA, key 0) | 171087 | 12,556 |
| Replay refused | 171089 | – |
| Withdrawal 2 (0.250000000001 KDA, key 1) | 171090 | 12,890 |

Also checked: an ordinary key could not spend the vault account ("Capability not acquired"); dry runs with a changed amount, a changed recipient and a damaged signature were refused ("Invalid one-time signature").

## Run 2 – December 5, 2026: 33 of 33 checks

Same script after the signing-tool fixes, with one added scenario. The contract was already deployed and unchanged.

| Step | Block | Gas |
|---|---|---|
| Second load refused | 171463 | – |
| Create vault | 171465 | 205 |
| Deposit 5 KDA | 171468 | 268 |
| Withdrawal 1 (1.5 KDA, key 0) | 171470 | 11,267 |
| Replay refused | 171472 | – |
| Withdrawal 2 (0.250000000001 KDA, key 1) | 171474 | 12,888 |
| Validly signed withdrawal of 10 KDA fails, "Insufficient funds" | 171476 | – |
| Top up 10 KDA | 171478 | 271 |
| The same signed withdrawal succeeds (key 2) | 171480 | 12,236 |

After the failed withdrawal the vault was still on key 2 and both balances were unchanged. After the top-up the same signed request moved the vault to key 3.

## Recorded browser withdrawal

A separate withdrawal made through the demo page, shown in the recording on the technical note: block 171879, 13,516 gas, 4,443 bytes, key 0 to key 1, balance 5 to 4 test KDA.

## Limits

These are devnet transactions with test KDA. The block gas limit was not read from the node; the per-block estimate assumes 150,000.
