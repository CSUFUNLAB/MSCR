"""Offline tests of replay integrity and projected database execution."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mscr import candidate, host
from mscr.experiments import dialogue


def fixture():
    op = "search"
    attrs = {"kind": "enum", "identity": False, "description": "color",
             "grammar": "literal", "ops": ["equal_to"], "values": ["blue", "green"]}
    table = {"1": {"color": "green"}, "2": {"color": "blue"}}
    service = dict(
        fields={op: {"color": attrs}}, labels={op: "item"}, aliases={}, shared={},
        display={op: ["label", {"1": "Ink", "2": "Paper"}]},
        tables={op: dict(revision="rev", mode="exact", rows=table)},
    )
    return op, service


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf8") as f:
        f.write(json.dumps(obj) + "\n")


def archive(root):
    op, service = fixture()
    cat, world, _ = dialogue.context(service)
    j = dict(operation=op, question="User: Find green items.", announcement="",
             follow="User: Same filters.")
    old = {"a": {"color": "blue"}, "b": {"color": "blue"}}
    base = candidate.checkpoint(j, old, cat.registry, world.query)
    declaration = host.declaration(op, cat.metadata(op))
    pin = host.revision(dict.fromkeys("ab", declaration), old)
    records, bills = {}, []

    def ask(stage, frame, request):
        raw = {"color": "green"} if stage == "a" else {"action": "KEEP"}
        settings = dict(model="stub", seed=1)
        records[stage] = dict(prompt=host.digest(request), settings=settings,
                              reply=json.dumps(raw), tokens=1, finish="stop")
        bills.append(dict(role=stage, id=stage, seed=1, tokens=1, finish="stop"))
        return raw

    p = candidate.generate(j, base, cat, ask, world.query, bills=bills)
    task = dict(key="w", cohort="held", model="stub", service_id="shared", public=j,
                initial=base, pin=pin, arms={"MSCR": ["a", "b"]}, requests=records)
    write(root / "tasks/held.jsonl.gz", task)
    write(root / "services/held.json.gz", dict(services={"shared": service}, roles={"stub": {}}))
    return p


class ReplayTests(unittest.TestCase):
    def test_service_is_live_and_copies_receipts(self):
        op, service = fixture()
        world = dialogue.context(service)[1]
        observed = world.query(op, {"color": "GREEN"})
        self.assertEqual(observed["ids"], ["1"])
        observed["ids"].clear()
        self.assertEqual(world.query(op, {"color": "GREEN"})["ids"], ["1"])
        self.assertEqual(world.query(op, {"color": "anything else"})["ids"], [])
        with self.assertRaises(ValueError):
            world.query(op, {"unknown": "value"})

    def test_membership_numeric_ties_and_ranges(self):
        op, service = fixture()
        table = service["tables"][op]
        table.update(
            mode="bi", required=[], rows={
                "2": {"name": "First", "color": ["green", "gray"], "rating": 4},
                "10": {"name": "Second", "color": ["green", "blue"], "rating": 4},
            },
        )
        world = dialogue.World(service)
        event = world.query(op, {"color": "one_of(gray,green)"})
        self.assertEqual(event["ids"], ["10", "2"])
        self.assertEqual(event["view"]["shown"], ["First"])
        table.update(mode="cross", rows={"X": {"size": 6}, "Y": {"size": 8}})
        service["fields"][op] = {"size": {"kind": "range", "identity": False}}
        self.assertEqual(dialogue.World(service).query(op, {"size": "5-7"})["ids"], ["X"])

    def test_frozen_calls_without_checks_and_with_checks(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            expected = archive(root)
            row = next(dialogue.rows(root, "held"))
            self.assertIsNone(row["checks"])
            self.assertEqual(dialogue.generate(row), expected)
            write(root / "checks/held.json.gz", {"w": {"MSCR": host.digest(expected)}})
            checked = next(dialogue.rows(root, "held"))
            self.assertEqual(dialogue.generate(checked), expected)
            checked["requests"]["b"]["tokens"] += 1
            with self.assertRaisesRegex(dialogue.ReplayMismatch, "packet"):
                dialogue.generate(checked)

    def test_replay_never_falls_back_on_mismatch(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive(root)
            row = next(dialogue.rows(root, "held"))
            with self.assertRaisesRegex(dialogue.ReplayMismatch, "prompt"):
                changed = deepcopy(row)
                changed["requests"]["a"]["prompt"] = "different"
                dialogue.generate(changed)
            with self.assertRaisesRegex(dialogue.ReplayMismatch, "checkpoint"):
                row["initial"]["trace"]["b"]["event"]["ids"] = ["wrong"]
                dialogue.build(row)


class LocalCandidateTests(unittest.TestCase):
    def test_role_costs_cached_per_model_and_action_seeds_fixed(self):
        from mscr.experiments import live
        from mscr.experiments.backend import seed

        op, service = fixture()
        col = service["fields"][op].pop("color")
        service["fields"][op] = {
            "sender": dict(col, description="original owner"),
            "recipient": dict(col, description="new owner"),
        }
        service["tables"][op]["rows"] = {
            "1": dict(sender="green", recipient="green"),
            "2": dict(sender="blue", recipient="green"),
        }
        ctx = dialogue.context(service)
        cat, world, _ = ctx
        j = dict(operation=op, question="User: Send to green.",
                 announcement="", follow="User: Same filters.")
        before = dict(sender="green", recipient="green")
        row = dict(
            key="synthetic", model="small", public=j,
            initial=candidate.checkpoint(j, dict.fromkeys("ab", before), cat.registry, world.query),
        )

        class Stub:
            def __init__(self):
                self.calls = []

            def text(self, system, user, *, seed, max_tokens, grammar, temperature):
                if temperature == 0:
                    reply = dict(source="sender", goal="recipient")
                elif "Current query response" in user:
                    reply = dict(action="KEEP")
                else:
                    reply = before
                self.calls.append(dict(id=str(len(self.calls)), tokens=10, finish="stop",
                                       seed=seed, max_tokens=max_tokens, temperature=temperature))
                return json.dumps(reply)

        cache, model = {}, Stub()
        for expected in (4, 6):
            p = live.generate(row, "MSCR", ctx, backend=model, role_cache=cache)
            self.assertEqual(len(model.calls), expected)
            self.assertEqual([v["seed"] for v in p["bills"]],
                             [seed("common35", "small", "synthetic", "action", s) for s in "ab"])
            self.assertEqual(sum(v["tokens"] for v in p["bills"]), 20)
        self.assertEqual([r["seed"] for r in model.calls[:2]], [723519, 723519])
        self.assertEqual([r["max_tokens"] for r in model.calls[:2]], [96, 96])
        self.assertEqual([r["temperature"] for r in model.calls[2:]], [0.8] * 4)
        self.assertEqual(len(next(iter(cache["small"].values()))["calls"]), 2)
        live.generate(dict(row, model="other"), "MSCR", ctx, backend=model, role_cache=cache)
        self.assertEqual(len(model.calls), 10)
        self.assertEqual(set(cache), {"small", "other"})
