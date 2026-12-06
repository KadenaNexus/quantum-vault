#!/usr/bin/env python3
"""The recipient check must say "payable" only on a clear answer.
Run: python3 web/test_recipient_check.py   (no node needed)"""
import os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "server"))
import vault_gateway as g  # noqa: E402

K = "k:" + "a" * 64


class RecipientCheck(unittest.TestCase):
    def answer(self, ok, value):
        g.read = lambda code, data=None: (ok, value)
        return g.recipient_state(K)

    def test_clear_answers(self):
        self.assertEqual(self.answer(True, "absent"), {"exists": False, "payable": True})
        self.assertEqual(self.answer(True, "match"), {"exists": True, "payable": True})
        self.assertEqual(self.answer(True, "mismatch"), {"exists": True, "payable": False})

    def test_anything_else_is_unknown_and_refused(self):
        for ok, value in ((False, {"message": "row not found"}), (False, {"message": "gas limit exceeded"}),
                          (False, None), (True, None), (True, True), (True, "something else"), (True, {"x": 1})):
            with self.assertRaises(g.Refused):
                self.answer(ok, value)

    def test_node_outage_is_refused(self):
        def down(code, data=None):
            raise g.Refused("the devnet node is not reachable")
        g.read = down
        with self.assertRaises(g.Refused):
            g.recipient_state(K)

    def test_malformed_input_never_reaches_pact(self):
        g.read = lambda code, data=None: self.fail("read was called")
        for bad in (K + "\n", "\n" + K, K + " ", "k:abc", K.upper(), K + '") (coin.transfer', 5, None):
            with self.assertRaises(g.Refused):
                g.recipient({"recipient": bad})
        for key in ("vaultId",):
            with self.assertRaises(g.Refused):
                g.vault({key: "A" * 43 + "\n"})
        with self.assertRaises(g.Refused):
            g.deposit({"vaultId": "A" * 43, "amount": "1\n"})


class VisitorLimits(unittest.TestCase):
    def test_counts_per_key_and_window(self):
        table = {}
        self.assertTrue(all(g._count(table, "a", 60, 3) for _ in range(3)))
        self.assertFalse(g._count(table, "a", 60, 3))        # the fourth in the window is refused
        self.assertTrue(g._count(table, "b", 60, 3))         # another visitor is not affected
        table["a"] = [t - 61 for t in table["a"]]            # a minute later
        self.assertTrue(g._count(table, "a", 60, 3))

    def test_one_visitor_cannot_use_up_the_hour(self):
        g.VISITOR_SENDS.clear()
        g.SEND_TIMES.clear()
        g.VISITOR.address = "203.0.113.7"
        calls = []

        def fake_post(path, body):
            calls.append(path)
            if path == "/local":
                return {"gas": 100, "result": {"status": "success", "data": "ok"}}
            if path == "/send":
                return {"requestKeys": ["x"]}
            return {body["requestKeys"][0]: {"gas": 100, "result": {"status": "success", "data": "ok"}, "metaData": {}}}
        g.post = fake_post
        for _ in range(g.MAX_SENDS_PER_VISITOR):
            self.assertTrue(g.transact("(+ 1 1)", {}, g.GAS_CAP)["ok"])
        sent = calls.count("/send")
        with self.assertRaises(g.Refused):
            g.transact("(+ 1 1)", {}, g.GAS_CAP)
        self.assertEqual(calls.count("/send"), sent)          # the refused one was never sent
        g.VISITOR.address = "203.0.113.8"                     # someone else can still use the page
        self.assertTrue(g.transact("(+ 1 1)", {}, g.GAS_CAP)["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
