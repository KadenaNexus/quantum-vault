#!/usr/bin/env python3
"""Tests for the signing tool. Run: python3 signer/test_kqv.py

These test the tool against a Python mirror of the contract's check.
The Pact REPL tests (tests/quantum-vault.repl) test the contract itself.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kqv  # noqa: E402
import gen_vectors  # noqa: E402

PHRASE = gen_vectors.TEST_PHRASE
MODULE = gen_vectors.MODULE
NET = gen_vectors.NETWORK
ALICE = "k:" + "a" * 64
BOB = "k:" + "b" * 64


def _try_record(args):
    d, i = args
    try:
        kqv.record_signature(d, "vault", 0, f"digest-{i}")
        return 1
    except kqv.VaultError:
        return 0


def accepted(v, counter, recipient, amount, next_fp, signature) -> bool:
    """What the contract's withdraw check would decide."""
    digest = kqv.message_digest(v.domain, v.chain_id, v.vault_id, counter, recipient, amount, next_fp)
    return kqv.signature_fingerprint(
        v.domain, v.chain_id, v.salt, counter, digest, signature
    ) == v.fingerprint(counter)


class HashRules(unittest.TestCase):
    def test_matches_pact_documented_values(self):
        self.assertEqual(kqv.ph("hello"), "Mk3PAn3UowqTLEQfNlol6GsXPe-kuOWJSCU0cbgbcs8")
        self.assertEqual(kqv.hash_to_int("q80"), 43981)

    def test_digits(self):
        d = kqv.digits(kqv.ph("x"))
        self.assertEqual(len(d), 67)
        self.assertTrue(all(0 <= x <= 15 for x in d))
        c = sum(15 - x for x in d[:64])
        self.assertEqual(d[64] + 16 * d[65] + 256 * d[66], c)
        m = kqv.hash_to_int(kqv.ph("x"))
        self.assertEqual(sum(x << (4 * k) for k, x in enumerate(d[:64])), m)

    def test_amount_units(self):
        self.assertEqual(kqv.amount_units("1.5"), 1500000000000)
        self.assertEqual(kqv.amount_units("0.000000000001"), 1)
        self.assertEqual(kqv.amount_units("1.0"), 10 ** 12)
        self.assertEqual(kqv.amount_units("123456789"), 123456789 * 10 ** 12)
        for units, text in ((10 ** 12, "1.0"), (1500000000000, "1.5"), (1, "0.000000000001"), (25 * 10 ** 11, "2.5")):
            self.assertEqual(kqv.amount_text(units), text)
            self.assertEqual(kqv.amount_units(text), units)
        for bad in ("0", "-1", "0.0000000000001", "abc", "1.00000000000000000000000000001", "1e3", "+1", " ", "1.",
                    ".5", "NaN", "Infinity", "1,5", "1\n", " 1", "1 "):
            with self.assertRaises(kqv.VaultError):
                kqv.amount_units(bad)


class Signing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = kqv.Vault(PHRASE, NET, "1", MODULE)
        cls.w = cls.v.sign(0, ALICE, "1.5")

    def test_valid_signature_accepted(self):
        w = self.w
        self.assertEqual(len(w["signature"]), 67)
        self.assertTrue(accepted(self.v, 0, ALICE, "1.5", w["next-fingerprint"], w["signature"]))
        self.assertEqual(w["next-fingerprint"], self.v.fingerprint(1))

    def test_deterministic(self):
        again = kqv.Vault(PHRASE, NET, "1", MODULE).sign(0, ALICE, "1.5")
        self.assertEqual(again, self.w)

    def test_any_change_rejected(self):
        w, v = self.w, self.v
        nf, sig = w["next-fingerprint"], w["signature"]
        self.assertFalse(accepted(v, 0, BOB, "1.5", nf, sig))
        self.assertFalse(accepted(v, 0, ALICE, "1.500000000001", nf, sig))
        self.assertFalse(accepted(v, 0, ALICE, "1.5", v.fingerprint(2), sig))
        self.assertFalse(accepted(v, 1, ALICE, "1.5", nf, sig))
        for i in (0, 33, 66):
            bad = list(sig)
            bad[i] = kqv.ph(bad[i])
            self.assertFalse(accepted(v, 0, ALICE, "1.5", nf, bad))
        with self.assertRaises(kqv.VaultError):
            accepted(v, 0, ALICE, "1.5", nf, sig[:66])

    def test_signature_is_tied_to_network_and_module(self):
        """The same keys and the same withdrawal, read under another deployment's
        domain, must not verify: this is what the contract does on chain."""
        v = self.v
        w = v.sign(0, ALICE, "1.5")
        self.assertEqual(v.domain, f"kqv2|{NET}|{MODULE}")
        for domain in (kqv.domain_of("mainnet01", MODULE), kqv.domain_of(NET, "other.quantum-vault-v2")):
            digest = kqv.message_digest(domain, v.chain_id, v.vault_id, 0, ALICE, "1.5", w["next-fingerprint"])
            self.assertNotEqual(digest, w["digest"])
            self.assertNotEqual(
                kqv.signature_fingerprint(domain, v.chain_id, v.salt, 0, digest, w["signature"]), v.fingerprint(0))
            self.assertNotEqual(
                kqv.signature_fingerprint(domain, v.chain_id, v.salt, 0, w["digest"], w["signature"]), v.fingerprint(0))
            self.assertNotEqual(kqv.vault_id_of(domain, v.chain_id, v.salt, v.fingerprint(0)), v.vault_id)

    def test_network_chain_module_and_vault_number_separate_keys(self):
        base = self.v
        for other in (
            kqv.Vault(PHRASE, "mainnet01", "1", MODULE),
            kqv.Vault(PHRASE, NET, "2", MODULE),
            kqv.Vault(PHRASE, NET, "1", "other.quantum-vault"),
            kqv.Vault(PHRASE, NET, "1", MODULE, 1),
        ):
            self.assertNotEqual(other.salt, base.salt)
            self.assertNotEqual(other.fingerprint(0), base.fingerprint(0))
            self.assertNotEqual(other.vault_id, base.vault_id)
        for net, chain, module in (("Main Net", "1", MODULE), ("mainnet01\n", "1", MODULE), (NET, "1\n", MODULE),
                                   (NET, "1", MODULE + "\n"), (NET, "1", "a|b")):
            with self.assertRaises(kqv.VaultError):
                kqv.Vault(PHRASE, net, chain, module)

    def test_signature_for_other_chain_rejected(self):
        # Same salt and key, different chain id in the hashes: must not verify.
        w = self.w
        digest = kqv.message_digest(self.v.domain, "2", self.v.vault_id, 0, ALICE, "1.5", w["next-fingerprint"])
        fp = kqv.signature_fingerprint(self.v.domain, "2", self.v.salt, 0, digest, w["signature"])
        self.assertNotEqual(fp, self.v.fingerprint(0))

    def test_key_chain(self):
        v = self.v
        w1 = v.sign(1, BOB, "0.25")
        self.assertTrue(accepted(v, 1, BOB, "0.25", w1["next-fingerprint"], w1["signature"]))
        self.assertFalse(accepted(v, 0, BOB, "0.25", w1["next-fingerprint"], w1["signature"]))

    def test_bad_recipient_refused(self):
        good = "k:" + "a" * 64
        for bad in (good + "\n", "\n" + good, good + " ", " " + good, good + "\r\n"):
            with self.assertRaises(kqv.VaultError):
                self.v.sign(0, bad, "1")
            with self.assertRaises(kqv.VaultError):
                kqv.k_guard(bad)
        for bad in ("alice", "k:abc|def", "", "k:abc", "k:" + "A" * 64, "k:" + "a" * 63, "w:" + "a" * 43 + ":keys-all",
                    "c:" + "a" * 43, "r:some.keyset"):
            with self.assertRaises(kqv.VaultError):
                self.v.sign(0, bad, "1")

    def test_request_shape(self):
        req = kqv.withdraw_request(MODULE, self.w, kqv.k_guard(ALICE))
        self.assertIn(f"({MODULE}.withdraw ", req["code"])
        self.assertEqual(req["data"]["recipient-guard"]["keys"], ["a" * 64])
        self.assertEqual(req["data"]["amount"], {"decimal": "1.5"})
        whole = kqv.withdraw_request(MODULE, self.v.sign(0, ALICE, "2"), kqv.k_guard(ALICE))
        self.assertEqual(whole["data"]["amount"], {"decimal": "2.0"})


class Phrase(unittest.TestCase):
    def test_new_phrase_is_valid(self):
        p = kqv.new_phrase()
        self.assertEqual(len(p.split()), 24)
        self.assertEqual(kqv.check_phrase(p), p)
        self.assertNotEqual(p, kqv.new_phrase())

    def test_typos_caught(self):
        words = PHRASE.split()
        with self.assertRaises(kqv.VaultError):
            kqv.check_phrase(" ".join(words[:23] + ["zoo"]))
        with self.assertRaises(kqv.VaultError):
            kqv.check_phrase(" ".join(words[:23] + ["notaword"]))
        with self.assertRaises(kqv.VaultError):
            kqv.check_phrase(" ".join(words[:12]))


class OneTimeRule(unittest.TestCase):
    def test_second_message_for_same_key_refused(self):
        with tempfile.TemporaryDirectory() as d:
            kqv.record_signature(d, "vault", 0, "digest-A")
            kqv.record_signature(d, "vault", 0, "digest-A")  # same message: fine
            with self.assertRaises(kqv.VaultError):
                kqv.record_signature(d, "vault", 0, "digest-B")
            kqv.record_signature(d, "vault", 1, "digest-C")
            with self.assertRaises(kqv.VaultError):
                kqv.record_signature(d, "vault", 0, "digest-A")  # key 0 retired

    def test_two_runs_at_once_cannot_both_use_a_key(self):
        # Many processes try to record different messages for key 0 at the same moment.
        import multiprocessing
        for _ in range(8):
            with tempfile.TemporaryDirectory() as d:
                with multiprocessing.Pool(8) as pool:
                    wins = pool.map(_try_record, [(d, i) for i in range(8)])
                self.assertEqual(sum(wins), 1)
                self.assertEqual(len(kqv.load_state(d, "vault")), 1)
                self.assertFalse([f for f in os.listdir(d) if f.endswith((".tmp", ".lock"))])

    def test_same_message_can_be_recorded_again_after_restart(self):
        with tempfile.TemporaryDirectory() as d:
            kqv.record_signature(d, "vault", 0, "digest-A")
            kqv.record_signature(d, "vault", 0, "digest-A")
            self.assertEqual(kqv.load_state(d, "vault"), {"0": "digest-A"})

    def test_left_over_lock_stops_signing(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "vault.lock"), "w").close()
            with self.assertRaises(kqv.VaultError):
                with kqv._VaultLock(d, "vault", wait=0.2):
                    pass

    def test_cli_sign_twice(self):
        with tempfile.TemporaryDirectory() as d:
            os.environ["KQV_PHRASE"] = PHRASE
            try:
                base = ["sign", "--network", NET, "--chain", "1", "--module", MODULE, "--counter", "0",
                        "--state-dir", d, "--out", os.path.join(d, "req.json")]
                self.assertEqual(kqv.main(base + ["--recipient", ALICE, "--amount", "1"]), 0)
                self.assertEqual(kqv.main(base + ["--recipient", ALICE, "--amount", "1"]), 0)
                self.assertEqual(kqv.main(base + ["--recipient", BOB, "--amount", "1"]), 1)
                self.assertEqual(kqv.main(base + ["--recipient", ALICE, "--amount", "2"]), 1)
            finally:
                del os.environ["KQV_PHRASE"]


class Vectors(unittest.TestCase):
    def test_vectors_file_is_current(self):
        import json
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "tests", "vectors.repl")
        with open(path) as f:
            text = f.read()
        data = json.loads(text[text.index("(env-data") + len("(env-data"):text.rindex(")")])
        self.assertEqual(data, gen_vectors.build())


if __name__ == "__main__":
    unittest.main(verbosity=1)
