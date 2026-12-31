"""Synthetic offline tests for the original open and dynamic retrieval pipelines."""

import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mscr.experiments.retrieval_agent import TABLE, calc
from mscr.experiments.retrieval_fresh import local_lookup, public_question
from mscr.experiments.retrieval_io import Roles, read_private, request, sig
from mscr.experiments.retrieval_open import run_question


def model(system, user, *, seed, max_tokens, grammar, temperature):
    # The only example in this file is constructed. No benchmark text is used.
    if max_tokens == 52:
        return "new copper count" if "Previous checkpoint:" in user else "red stock report"
    if max_tokens == 44:
        return "unlisted detail"
    if max_tokens == 196:
        return '{"support":"count","candidate":"7"}'
    if max_tokens == 384:
        return '{"work":"count","formula":"3+4","proposal":"7"}'
    if grammar:
        return '{"answer":"7"}'
    return "Check the total"


class RetrievalTests(unittest.TestCase):
    def test_local_record_and_scope_execution(self):
        tools = local_lookup([
            dict(title="red stock report", url="doc:one", excerpt="red stock report"),
            dict(title="new copper count", url="doc:two", excerpt="new copper count"),
            dict(title="copper", url="doc:three", excerpt="copper"),
        ])
        run = run_question("Count the items", lookup=tools, text=model, methods=TABLE,
                           dynamic=True, controls=True)
        self.assertEqual(set(run["methods"]), set(TABLE))
        self.assertEqual(run["receipt"]["status"], "updated")
        self.assertEqual(len(run["dynamic"]), 2)
        for item in run["dynamic"]:
            self.assertEqual(item["answer"], "7")
            self.assertEqual([r["subsets"] for r in item["rows"]], [4, 4])
            self.assertEqual([r["committed"] for r in item["rows"]], [1, 1])
            self.assertTrue(all(r["tokens"] is None for r in item["rows"]))
        verdicts = {r["kind"]: r["allowed"] for r in run["controls"]}
        self.assertTrue(verdicts["clean"])
        self.assertFalse(verdicts["transient"])
        for branch in run["methods"].values():
            self.assertTrue(branch["commit"]["obs"]["committed"])

    def test_withheld_keeps_task(self):
        run = run_question("Count", text=model, lookup=lambda q: None, dynamic=True)
        self.assertEqual(run["receipt"]["status"], "egress_withheld")
        self.assertNotIn("dynamic", run)
        self.assertEqual(run["methods"]["MSCR"]["target"]["b"]["answer"], "7")

    def test_untrusted_content_never_reaches_calc_or_scout_as_code(self):
        self.assertEqual(calc("3+4"), "7")
        self.assertEqual(calc("x.method()"), "ERROR")
        self.assertEqual(calc("2**300"), "ERROR")
        self.assertEqual(public_question({"Question": "q", "Final answer": "secret"}), "q")
        self.assertEqual(public_question({"task": "q", "answer": "secret"}), "q")
        with self.assertRaises(ValueError):
            public_question({"Question": "q", "file_name": "file"})

    def test_cache_fails_closed(self):
        key = sig(request(68, "t", "reader0", "sys", "u", 44))
        ask = Roles(68, cache={key: dict(reply="v")}, allowed={"reader0"})
        self.assertEqual(ask({"id": "t"}, "reader0", "sys", "u", 44)["reply"], "v")
        with self.assertRaises(ValueError):
            ask({"id": "t"}, "reader0", "sys", "other", 44)
        with self.assertRaises(ValueError):
            ask({"id": "t"}, "reader1", "sys", "u", 44)

    def test_private_digest(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            data = gzip.compress(b"{}")
            (path / "example.json.gz").write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            (path / "manifest.json").write_text(json.dumps({"files": {"example": digest}}))
            self.assertEqual(read_private(path, "example"), {})
            (path / "example.json.gz").write_bytes(gzip.compress(b"[]"))
            with self.assertRaises(ValueError):
                read_private(path, "example")


if __name__ == "__main__":
    unittest.main()
