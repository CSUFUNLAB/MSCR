"""Synthetic, deterministic checks of the original five candidate policies."""

import json
import unittest

from mscr import candidate, host


def field(description, values):
    return dict(description=description, kind="enum", values=values,
                grammar="literal", ops=["equal_to"])


class Lookup:
    def __init__(self, fields, rows):
        self.fields = fields
        self.rows = rows
        self.registry = host.Directory({"lookup": ("label", {
            key: key for key in rows
        })}, ["lookup"])
        self.catalog = candidate.Catalog({"lookup": fields}, self.registry)

    def query(self, operation, args):
        ids = [key for key, row in self.rows.items()
               if all(row[k] == value for k, value in args.items())]
        return dict(ok=True, ids=ids, version=host.digest([operation, args, ids]),
                    view=dict(tool=operation, shown=ids, ok=True, count=len(ids)))

    def base(self, j, a, b):
        return candidate.checkpoint(j, dict(a=a, b=b), self.registry, self.query)


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.inventory = Lookup(
            {"color": field("color", ["red", "blue"]),
             "size": field("size", ["small", "large"])},
            {"Amber": dict(color="red", size="small"),
             "Cedar": dict(color="red", size="large"),
             "Indigo": dict(color="blue", size="large")},
        )
        self.j = dict(operation="lookup", question="User: Find red items.",
                      announcement="We have several options.",
                      follow="User: Only large ones.")

    def test_real_parent_read_then_follow_up(self):
        world = self.inventory
        old = world.base(self.j, dict(color="blue"), dict(color="blue", size="large"))
        saved = host.digest(old)
        calls = []

        def ask(stage, frame, request):
            calls.append(stage)
            system, user, grammar, cap = request
            self.assertTrue(system)
            self.assertIn("root ::=", grammar)
            self.assertEqual(cap, 256)
            if stage == "a":
                self.assertEqual(frame["follow"], "")
                self.assertNotIn("Only large ones.", user)
                return dict(color="red", size=None)
            self.assertIn("Amber", user)
            self.assertIn("Cedar", user)
            self.assertNotIn("Indigo", user)
            return dict(action="ADD", edits=dict(color=None, size="large"))

        p = candidate.generate(self.j, old, world.catalog, ask, world.query)
        self.assertEqual(calls, ["a", "b"])
        self.assertEqual(host.digest(old), saved)
        self.assertEqual(p["trace"]["b"]["event"]["ids"], ["Cedar"])
        self.assertEqual(p["binding"]["receipt"], p["trace"]["b"]["parent"])
        spec = dict.fromkeys("ab", host.declaration("lookup", world.fields))
        tx = host.apply(self.j, old, p, spec, host.revision(spec, old["pair"]),
                        world, world.registry, host=host.READ_ONLY)
        self.assertTrue(tx["published"])
        self.assertEqual(tx["tx"]["ops"], [("a", "color")])

    def test_withdrawal_and_new_constraint(self):
        j = dict(self.j, follow="User: Remove the color requirement and show only large ones.")
        w = self.inventory
        base = w.base(j, {}, {})

        def ask(stage, frame, request):
            if stage == "a":
                return dict(color="red", size=None)
            return dict(action="REMOVE", edits=dict(color="remove", size=None))

        arms = {arm: candidate.generate(j, base, w.catalog, ask, w.query, arm=arm)
                for arm in candidate.ARMS}
        self.assertEqual(arms["MSCR"]["pair"]["b"], dict(size="large"))
        self.assertEqual(arms["MSCR"]["trace"]["b"]["event"]["ids"], ["Cedar", "Indigo"])
        self.assertEqual(arms["no_AB_refine"]["pair"]["b"], {})
        self.assertEqual(arms["no_refine_role"]["pair"]["b"], {})

    def test_directed_field_missing_from_one_mention(self):
        labels = ["alpha", "beta", "gamma"]
        w = Lookup(
            {"sender": field("source of letter", labels),
             "recipient": field("addressee", labels)},
            {"Invoice": dict(sender="alpha", recipient="alpha"),
             "Order": dict(sender="beta", recipient="alpha")},
        )
        j = dict(operation="lookup", question="User: Find mail sent to Alpha.",
                 announcement="", follow="User: Same filters.")
        role_prompts = []

        def classify(key, system, user, seed, cap, grammar, temperature):
            role_prompts.append(user)
            return dict(reply=json.dumps(dict(source="sender", goal="recipient")),
                        id="stub", usage=dict(total_tokens=1))

        roles = candidate.classify_roles(w.fields, classify)
        self.assertEqual(len(role_prompts), 2)
        self.assertNotEqual(role_prompts[0], role_prompts[1])
        self.assertTrue(all("alpha" not in t.lower() for t in role_prompts))
        duplicated = dict(sender="alpha", recipient="alpha")
        base = w.base(j, duplicated, duplicated)

        def ask(stage, frame, request):
            return duplicated if stage == "a" else dict(action="KEEP")

        arms = {arm: candidate.generate(j, base, w.catalog, ask, w.query, arm=arm,
                                        rolespec=roles) for arm in candidate.ARMS}
        for arm in ("MSCR", "no_AB_refine", "no_AB_guard"):
            self.assertEqual(arms[arm]["pair"]["a"], dict(recipient="alpha"))
            self.assertEqual(arms[arm]["pair"]["b"], dict(recipient="alpha"))
        for arm in ("no_role", "no_refine_role"):
            self.assertEqual(arms[arm]["pair"], base["pair"])

    def test_private_grade_never_reaches_model(self):
        w = self.inventory
        base = w.base(self.j, {}, {})
        with self.assertRaisesRegex(ValueError, "Unexpected input fields"):
            candidate.generate(dict(self.j, grade=True), base, w.catalog,
                               lambda *_: self.fail("model called"), w.query)
