#!/usr/bin/env python3
"""Kadena Quantum Vault signing tool (kqv2).

Python 3.9+, standard library only. Research code, not audited.

Commands:
  new-phrase   create a 24-word recovery phrase
  init         show a vault's id, salt and first key; print the create call
  sign         sign one withdrawal with the vault's current one-time key
  selftest     check the hashing against Pact's documented value

Every hash here is Pact's `hash` of a string:
    PH(s) = base64url_unpadded( Blake2b-256( utf8(s) ) )
The rules are specified in docs/design-note.md and must stay identical to
pact/quantum-vault.pact.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import time
import unicodedata

VERSION = "kqv2"
CHAINS = 67
MSG_CHAINS = 64
MAX_DIGIT = 15
HASH_LEN = 43
UNITS = 10 ** 12
HASH_RE = re.compile(r"\A[A-Za-z0-9_-]{43}\Z")
K_ACCOUNT_RE = re.compile(r"\Ak:[0-9a-f]{64}\Z")
AMOUNT_RE = re.compile(r"\A(\d{1,15})(?:\.(\d{1,12}))?\Z")
NETWORK_RE = re.compile(r"\A[a-z0-9][a-z0-9-]{0,39}\Z")

# (hash "hello") from the Pact documentation.
PACT_HELLO = "Mk3PAn3UowqTLEQfNlol6GsXPe-kuOWJSCU0cbgbcs8"


class VaultError(Exception):
    pass


# --------------------------------------------------------------------------
# Hashing rules (shared with the contract)
# --------------------------------------------------------------------------

def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def ph(s: str) -> str:
    """Pact's (hash "<s>")."""
    return b64(hashlib.blake2b(s.encode("utf-8"), digest_size=32).digest())


def hash_to_int(h: str) -> int:
    """Pact's (str-to-int 64 h)."""
    return int.from_bytes(base64.urlsafe_b64decode(h + "=" * (-len(h) % 4)), "big")


def domain_of(network_id: str, module: str) -> str:
    """The contract's DOMAIN.

    It starts the hashed string of every vault id, key fingerprint and
    withdrawal digest, and so ties them to one network and one module.
    """
    return f"{VERSION}|{network_id}|{module}"


def key_prefix(chain_id: str, salt: str, counter: int) -> str:
    return f"{VERSION}|{chain_id}|{salt}|{counter}|"


def vault_id_of(domain: str, chain_id: str, salt: str, fingerprint: str) -> str:
    return ph(f"{domain}|vault|{chain_id}|{salt}|{fingerprint}")


def amount_units(amount) -> int:
    """Whole smallest units (10^-12 KDA), read exactly from the digits typed.

    No floating point and no rounding: more than 12 decimals, exponents,
    signs and anything else that is not plain digits are refused.
    """
    m = AMOUNT_RE.fullmatch(str(amount))
    if not m:
        raise VaultError("Amount must be a plain number with at most 12 decimals")
    units = int(m.group(1)) * UNITS + int((m.group(2) or "").ljust(12, "0"))
    if units <= 0:
        raise VaultError("Amount must be positive")
    return units


def amount_text(units: int) -> str:
    """The one way an amount is written in a request, e.g. 1500000000000 -> "1.5"."""
    whole, frac = divmod(units, UNITS)
    return f"{whole}.{str(frac).rjust(12, '0').rstrip('0') or '0'}"


def message_digest(domain, chain_id, vault_id, counter, recipient, amount, next_fp) -> str:
    return ph(
        f"{domain}|withdraw|{chain_id}|{vault_id}|{counter}|{recipient}|"
        f"{amount_units(amount)}|{next_fp}"
    )


def digits(digest: str) -> list:
    m = hash_to_int(digest)
    msg = [(m >> (4 * k)) & 15 for k in range(MSG_CHAINS)]
    c = sum(MAX_DIGIT - d for d in msg)
    return msg + [c & 15, (c >> 4) & 15, (c >> 8) & 15]


def walk(prefix: str, i: int, start: int, x: str) -> str:
    """Chain i from position `start` to the end (position 15)."""
    p = f"{prefix}{i}|"
    for j in range(start, MAX_DIGIT):
        x = ph(f"{p}{j}|{x}")
    return x


def walk_to(prefix: str, i: int, x: str, stop: int) -> str:
    """Chain i from position 0 to position `stop`."""
    p = f"{prefix}{i}|"
    for j in range(stop):
        x = ph(f"{p}{j}|{x}")
    return x


def fingerprint_of_ends(domain: str, prefix: str, ends: list) -> str:
    return ph(domain + "|" + prefix + "pk|" + "".join(ends))


def signature_fingerprint(domain, chain_id, salt, counter, digest, signature) -> str:
    """Mirror of the contract's signature-fingerprint."""
    if len(signature) != CHAINS:
        raise VaultError("Signature must have exactly 67 elements")
    if any(len(x) != HASH_LEN for x in signature):
        raise VaultError("Each signature element must be 43 characters")
    prefix = key_prefix(chain_id, salt, counter)
    ds = digits(digest)
    return fingerprint_of_ends(
        domain, prefix, [walk(prefix, i, ds[i], signature[i]) for i in range(CHAINS)]
    )


# --------------------------------------------------------------------------
# Recovery phrase and key derivation (signer only; never on chain)
# --------------------------------------------------------------------------

def _wordlist() -> list:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bip39_english.txt")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except (FileNotFoundError, NotADirectoryError):
        # Running from a packed .zip: read the list from inside it.
        raw = __loader__.get_data(os.path.join(os.path.dirname(__file__), "bip39_english.txt"))
    if hashlib.sha256(raw).hexdigest() != (
        "2f5eed53a4727b4bf8880d8f3f199efc90e58503646d9ff8eff3a2ed3b24dbda"
    ):
        raise VaultError("bip39_english.txt is not the standard BIP39 word list")
    return raw.decode("ascii").split()


def new_phrase() -> str:
    """A 24-word BIP39 phrase (256 bits of entropy)."""
    words = _wordlist()
    entropy = secrets.token_bytes(32)
    bits = bin(int.from_bytes(entropy, "big"))[2:].zfill(256)
    bits += bin(hashlib.sha256(entropy).digest()[0])[2:].zfill(8)
    return " ".join(words[int(bits[k:k + 11], 2)] for k in range(0, 264, 11))


def check_phrase(phrase: str) -> str:
    words = _wordlist()
    parts = unicodedata.normalize("NFKD", phrase).lower().split()
    if len(parts) != 24:
        raise VaultError("The recovery phrase must have 24 words")
    try:
        bits = "".join(bin(words.index(w))[2:].zfill(11) for w in parts)
    except ValueError:
        raise VaultError("The recovery phrase contains a word that is not in the list")
    entropy = int(bits[:256], 2).to_bytes(32, "big")
    if bin(hashlib.sha256(entropy).digest()[0])[2:].zfill(8) != bits[256:]:
        raise VaultError("The recovery phrase checksum is wrong (typo?)")
    return " ".join(parts)


class Vault:
    """All keys of one vault, derived from the phrase.

    The network id, the chain id, the module name and the vault number are
    part of the derivation, so the same phrase never produces the same
    one-time key for two different networks (devnet and mainnet), chains,
    deployments or vaults.
    """

    def __init__(self, phrase: str, network_id: str, chain_id: str, module: str, vault_number: int = 0):
        phrase = check_phrase(phrase)
        if not NETWORK_RE.fullmatch(network_id):
            raise VaultError("Bad network id (for example: mainnet01, development)")
        if not re.fullmatch(r"[0-9]{1,3}", chain_id):
            raise VaultError("Chain id must be a number")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", module):
            raise VaultError("Bad module name")
        seed = hashlib.pbkdf2_hmac("sha512", phrase.encode(), b"mnemonic", 2048)
        self.network_id = network_id
        self.chain_id = chain_id
        self.module = module
        self.domain = domain_of(network_id, module)
        self._secret = ph(
            f"{VERSION}|secret|{b64(seed)}|{network_id}|{chain_id}|{module}|{vault_number}"
        )
        self.salt = ph(f"{VERSION}|salt|{self._secret}")
        self.vault_id = vault_id_of(self.domain, chain_id, self.salt, self.fingerprint(0))

    def _sk(self, counter: int, i: int) -> str:
        return ph(f"{VERSION}|sk|{self._secret}|{counter}|{i}")

    def fingerprint(self, counter: int) -> str:
        prefix = key_prefix(self.chain_id, self.salt, counter)
        return fingerprint_of_ends(
            self.domain, prefix,
            [walk_to(prefix, i, self._sk(counter, i), MAX_DIGIT) for i in range(CHAINS)],
        )

    def sign(self, counter: int, recipient: str, amount) -> dict:
        """Sign withdrawal number `counter`. Does not touch the state file."""
        # Only plain k: accounts. The recipient is inside the signed message,
        # so a name the chain can never pay would use up this key for nothing.
        if not K_ACCOUNT_RE.fullmatch(recipient):
            raise VaultError("Recipient must be a k: account: k: followed by 64 lowercase hex characters")
        units = amount_units(amount)
        next_fp = self.fingerprint(counter + 1)
        digest = message_digest(
            self.domain, self.chain_id, self.vault_id, counter, recipient, amount, next_fp
        )
        prefix = key_prefix(self.chain_id, self.salt, counter)
        ds = digits(digest)
        signature = [
            walk_to(prefix, i, self._sk(counter, i), ds[i]) for i in range(CHAINS)
        ]
        # Never release a signature that the contract would reject.
        if signature_fingerprint(
            self.domain, self.chain_id, self.salt, counter, digest, signature
        ) != self.fingerprint(counter):
            raise VaultError("Internal error: signature does not verify")
        return {
            "vault-id": self.vault_id,
            "counter": counter,
            "recipient": recipient,
            "amount": amount_text(units),
            "next-fingerprint": next_fp,
            "digest": digest,
            "signature": signature,
        }


# --------------------------------------------------------------------------
# One-time rule: a key may sign exactly one message, ever.
# --------------------------------------------------------------------------

def state_path(state_dir: str, vault_id: str) -> str:
    return os.path.join(state_dir, f"{vault_id}.json")


def load_state(state_dir: str, vault_id: str) -> dict:
    try:
        with open(state_path(state_dir, vault_id)) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


class _VaultLock:
    """One signer at a time per vault: a lock file created with O_EXCL."""

    def __init__(self, state_dir: str, vault_id: str, wait: float = 15.0):
        self.path = os.path.join(state_dir, f"{vault_id}.lock")
        self.wait = wait

    def __enter__(self):
        deadline = time.monotonic() + self.wait
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                if time.monotonic() > deadline:
                    raise VaultError(
                        f"Another signing run holds the lock for this vault ({self.path}).\n"
                        "If no other run is in progress, a run was interrupted: check the state\n"
                        "file next to it, then delete the lock file by hand."
                    )
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            os.remove(self.path)
        except FileNotFoundError:
            pass


def _sync_dir(path: str) -> None:
    """Make the renamed state file durable. A failure here is an error, not a detail:
    the caller must not show a signature whose record might not survive a crash."""
    if os.name != "posix":
        return  # Windows has no directory sync; the file itself was synced before the rename
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError as err:
        raise VaultError(f"Could not make the signing record durable ({err}). Not showing the signature.")
    finally:
        os.close(fd)


def record_signature(state_dir: str, vault_id: str, counter: int, digest: str) -> None:
    """Refuse a second, different message for the same key; else record it.

    The whole read, check and write happens under a per-vault lock, so two
    runs at the same moment cannot both decide that a key is unused. The
    record is on disk BEFORE the signature is shown.
    """
    os.makedirs(state_dir, exist_ok=True)
    with _VaultLock(state_dir, vault_id):
        state = load_state(state_dir, vault_id)
        seen = state.get(str(counter))
        if seen is not None and seen != digest:
            raise VaultError(
                f"Key {counter} of this vault has already signed a different withdrawal.\n"
                "A one-time key must never sign two messages. Submit the withdrawal\n"
                "you already signed (top up the vault if it failed for lack of funds)."
            )
        later = [int(k) for k in state if int(k) > counter]
        if later:
            raise VaultError(
                f"Key {max(later)} has already been used, so key {counter} is retired."
            )
        state[str(counter)] = digest
        fd, tmp = tempfile.mkstemp(dir=state_dir, prefix=f"{vault_id}.", suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, indent=1, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, state_path(state_dir, vault_id))
        _sync_dir(state_dir)


# --------------------------------------------------------------------------
# Transaction helpers
# --------------------------------------------------------------------------

def k_guard(recipient: str) -> dict:
    if not K_ACCOUNT_RE.fullmatch(recipient):
        raise VaultError("Recipient must be a k: account: k: followed by 64 lowercase hex characters")
    return {"keys": [recipient[2:]], "pred": "keys-all"}


def withdraw_request(module: str, signed: dict, guard: dict) -> dict:
    """Pact code + data for an exec transaction. Gas payer adds meta and signs."""
    return {
        "code": (
            f'({module}.withdraw (read-string "vault-id") (read-string "recipient") '
            '(read-keyset "recipient-guard") (read-decimal "amount") '
            '(read-string "next-fingerprint") (read-msg "signature"))'
        ),
        "data": {
            "vault-id": signed["vault-id"],
            "recipient": signed["recipient"],
            "recipient-guard": guard,
            "amount": {"decimal": signed["amount"]},
            "next-fingerprint": signed["next-fingerprint"],
            "signature": signed["signature"],
        },
        "counter": signed["counter"],
        "digest": signed["digest"],
    }


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

def read_phrase(args) -> str:
    if args.phrase_file:
        with open(args.phrase_file) as f:
            return f.read().strip()
    env = os.environ.get("KQV_PHRASE")
    if env:
        return env
    import getpass
    return getpass.getpass("Recovery phrase (hidden): ")


def selftest() -> None:
    assert ph("hello") == PACT_HELLO, "hash does not match Pact"
    assert hash_to_int("q80") == 43981, "str-to-int 64 does not match Pact"
    print("selftest ok: hashing matches Pact's documented values")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Kadena Quantum Vault signing tool (kqv2)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("new-phrase")
    sub.add_parser("selftest")
    for name in ("init", "sign"):
        s = sub.add_parser(name)
        s.add_argument("--network", required=True, help="network id: mainnet01, or development for a devnet")
        s.add_argument("--chain", required=True, help="chain id, e.g. 1")
        s.add_argument("--module", required=True, help="e.g. free.quantum-vault-v2")
        s.add_argument("--vault-number", type=int, default=0)
        s.add_argument("--phrase-file", help="file holding the phrase (else KQV_PHRASE or prompt)")
        if name == "sign":
            s.add_argument("--counter", type=int, required=True,
                           help="the vault's current counter, read from the chain")
            s.add_argument("--recipient", required=True)
            s.add_argument("--amount", required=True)
            s.add_argument("--state-dir",
                           default=os.path.join(os.path.expanduser("~"), ".kqv"))
            s.add_argument("--out", help="write the request JSON here instead of stdout")
    args = p.parse_args(argv)

    try:
        if args.cmd == "selftest":
            selftest()
        elif args.cmd == "new-phrase":
            print(new_phrase())
        else:
            selftest()
            vault = Vault(read_phrase(args), args.network, args.chain, args.module, args.vault_number)
            if args.cmd == "init":
                fp0 = vault.fingerprint(0)
                print(json.dumps({
                    "vault-id": vault.vault_id,
                    "salt": vault.salt,
                    "first-fingerprint": fp0,
                    "create": f'({args.module}.create-vault "{vault.salt}" "{fp0}")',
                }, indent=2))
            else:
                guard = k_guard(args.recipient)
                signed = vault.sign(args.counter, args.recipient, args.amount)
                record_signature(args.state_dir, vault.vault_id, args.counter, signed["digest"])
                out = json.dumps(withdraw_request(args.module, signed, guard), indent=1)
                if args.out:
                    with open(args.out, "w") as f:
                        f.write(out)
                    print(f"wrote {args.out}")
                else:
                    print(out)
    except VaultError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
