"""Offline checks for the versioned retrieval policy."""

import unittest
from unittest.mock import patch

from mscr import search


def doc(text):
    return {"title": "", "text": text}


class SearchTests(unittest.TestCase):
    def setUp(self):
        # b outranks a unless b is updated. It is absent from the anchor's reads.
        self.old = {"a": doc("other"), "b": doc("target target"), "c": doc("red")}
        self.updates = {"a": doc("target"), "b": doc("changed"), "c": doc("blue")}

    def run_case(self, **kwargs):
        return search.recover(self.old, self.updates, "target", ["unmatched"], **kwargs)

    def test_trigger_and_restart(self):
        result = self.run_case()
        fallback = self.run_case(method="TraceGuard")
        full = self.run_case(method="Full")
        self.assertEqual(result["mandatory"], ["a"])
        self.assertEqual(result["plan"]["route"], "contract")
        self.assertEqual(result["plan"]["scope"], ["a", "b"])
        self.assertTrue(result["plan"]["cert"]["issued"])
        self.assertEqual(fallback["plan"]["route"], "fallback_full")
        self.assertEqual(fallback["trace"], result["trace"][:2])
        self.assertEqual(fallback["application_hash"], full["application_hash"])
        self.assertEqual(result["checkpoint"], full["checkpoint"])
        self.assertEqual(result["reads"], full["reads"])
        self.assertEqual([r[0] for r in result["receipt"]], ["a", "b"])
        self.assertEqual(
            [(t["kind"], t["queries"], len(t["log"])) for t in result["trace"]],
            [("anchor", 2, 3), ("prefix", 1, 1), ("extension", 1, 1),
             ("extension", 2, 1), ("cache", 0, 0)],
        )
        self.assertEqual(result["trace"][-1]["scope"], ["a"])
        self.assertEqual(self.old["a"], doc("other"))

    def test_budget_keeps_last_sufficient_scope_without_certificate(self):
        result = self.run_case(limit=3)
        self.assertEqual(result["plan"]["route"], "budget")
        self.assertFalse(result["plan"]["cert"]["issued"])
        self.assertEqual(result["plan"]["scope"], ["a", "b"])
        self.assertEqual(len(result["trace"]), 4)
        self.assertEqual(result["reads"], self.run_case(method="Full")["reads"])

    def test_readers_bound_once_and_hidden_consumer_may_disagree(self):
        seen = []

        def followups(first):
            seen.append(first[0]["key"])
            return ["unmatched", "missing"]

        result = search.recover(self.old, self.updates, "target", followups)
        self.assertEqual(seen, ["a"])
        self.assertEqual(result["trace"][0]["queries"], 3)
        self.assertEqual(result["trace"][1]["queries"], 1)
        # Evaluate a new consumer after selection. It was not visible to ETAC.
        applied = {k: self.updates[k] for k in result["plan"]["scope"]}
        held = search.recover(self.old, applied, "target", ["blue"], method="Full")
        reference = search.recover(self.old, self.updates, "target", ["blue"], method="Full")
        self.assertNotEqual(held["reads"], reference["reads"])
        calibrated = search.recover(self.old, self.updates, "target", ["unmatched", "blue"])
        self.assertEqual(calibrated["mandatory"], ["a", "c"])
        self.assertEqual(calibrated["plan"]["scope"], ["a", "b", "c"])

    def test_direct_routes(self):
        result = search.recover({}, self.updates, "target", ["missing"])
        self.assertEqual(result["plan"]["route"], "lower_bound")
        self.assertEqual(result["plan"]["scope"], ["a"])
        self.assertNotIn("cert", result["plan"])
        required = search.recover({}, {"a": doc("target")}, "target", ["other"])
        self.assertEqual(required["plan"]["route"], "all_required")
        self.assertEqual(len(required["trace"]), 1)
        empty = search.recover({}, {"a": doc("other")}, "target", ["missing"])
        self.assertEqual(empty["plan"]["scope"], [])
        identical = search.recover(self.old, self.old, "target", ["other"])
        self.assertEqual(identical["plan"]["route"], "identical")
        self.assertEqual(identical["application_hash"], identical["checkpoint"])

    def test_reject_protected_change(self):
        original = search._Readers.observe

        def tamper(reader, db):
            result = original(reader, db)
            db.execute("UPDATE protected SET v='corrupt' WHERE k='note'")
            return result

        with patch.object(search._Readers, "observe", tamper):
            with self.assertRaisesRegex(RuntimeError, "protected state changed"):
                self.run_case(method="Full", protected={"note": "keep"})

    def test_invalid_inputs(self):
        for kwargs in ({"limit": 0}, {"method": "unknown"}, {"protected": {"first": "wrong"}}):
            with self.assertRaises(ValueError):
                self.run_case(**kwargs)
        with self.assertRaises(ValueError):
            search.recover(self.old, self.updates, "target", [])
        with self.assertRaises(ValueError):
            search.recover(self.old, {"a": {"text": "no title"}}, "target", ["x"])


if __name__ == "__main__":
    unittest.main()
