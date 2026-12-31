"""Synthetic batch fixtures. No private records, model service or external scorers required."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mscr.experiments import open_dataset as batch


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.inputs = {
            "GAIA": self.save("gaia.json", [
                {"task_id": "1", "Question": "Count the crates.", "Final answer": "private label"},
                {"task_id": "2", "Question": "Count boxes.", "file_name": "a.pdf", "Final answer": "7"}
            ]),
            "AssistantBench": self.save("dev.jsonl", {
                "id": "1", "task": "Count the pallets.", "answer": "private label",
                "gold_url": "secret location", "explanation": "secret explanation"
            })
        }
        self.corpus = self.save("evidence.json", [
            {"url": "one", "title": "Report", "text": "Crate inventory report"},
            {"url": "two", "title": "Revision", "excerpt": "Updated depot count"}
        ])

    def save(self, name, value):
        path = self.base / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def model(self, system, user, *, max_tokens, grammar, **kwargs):
        self.assertNotIn("private label", user + system)
        self.assertNotIn("secret", user + system)
        if max_tokens == 52:
            return "updated depot count" if "Previous checkpoint:" in user else "crate inventory report"
        if max_tokens == 384:
            return '{"work":"sum","formula":"3+4","proposal":"7"}'
        return '{"answer":"7"}' if grammar else "Check the total"

    def test_attachments_and_sampling(self):
        with self.assertRaises(ValueError):
            batch.tasks(self.inputs)
        attachments = self.save("extract.json", {"a.pdf": "File content"})
        items, labels, counts = batch.tasks(self.inputs, attachments=attachments)
        self.assertEqual(labels, {})
        self.assertEqual(len(items), 3)
        self.assertIn("File content", items[1]["question"])
        self.assertEqual(counts["GAIA"]["selected"], 2)
        items, _, counts = batch.tasks(self.inputs, limit=1)
        self.assertEqual(len(items), 2)
        self.assertEqual(counts["GAIA"]["above_limit"], 1)

    def test_run_and_score(self):
        items, refs, counts = batch.tasks(self.inputs, text_only=True, labelled=True)
        self.assertEqual(counts["GAIA"]["excluded_files"], 1)
        with batch.evidence(self.corpus) as (lookup, n):
            self.assertEqual(n, 2)
            self.assertIsNone(lookup("unsupported"))
            result = list(batch.predict(items, lookup, self.model, batch.TABLE))
        self.assertEqual(len(result), 2)
        self.assertTrue(all(r["status"] == "updated" for r in result))
        self.assertNotIn("private label", json.dumps(result))

        def judge(dataset, prediction, reference):
            self.assertEqual(reference, "private label")
            self.assertEqual(prediction, "7")
            return 1.0 if dataset == "GAIA" else 0.5

        scores = batch.grade(items, refs, result, scorer=judge)
        self.assertEqual(len(scores), 20)
        for score in scores:
            self.assertEqual(score["correct"], int(score["dataset"] == "GAIA"))
            self.assertIsNone(score["mean_tokens"])
        for bad in (result[:1], result * 2, [dict(result[0], question_hash="wrong")]):
            with self.assertRaises(ValueError):
                batch.grade(items, refs, bad, scorer=judge)

    def test_directory_and_cli(self):
        directory = self.base / "documents"
        directory.mkdir()
        (directory / "Depot.md").write_text("Updated depot count", encoding="utf-8")
        output = self.base / "out"
        args = ["open_dataset", "--gaia", str(self.inputs["GAIA"]), "--text-only",
                "--evidence", str(directory), "--output", str(output)]
        with patch("sys.argv", args + ["--validate-only"]), redirect_stdout(StringIO()):
            batch.main()
        self.assertFalse(output.exists())
        with patch("sys.argv", args + ["--model", "demo", "--url", "http://127.0.0.1:8080"]), (
            patch.object(batch.LocalModel, "text", self.model)
        ), redirect_stdout(StringIO()):
            batch.main()
        records = list(batch.records(output / "predictions.jsonl"))
        self.assertEqual(set(records[0]["methods"]), {"Initial", "MSCR"})

    def test_reject_duplicate_documents_and_hidden_labels(self):
        row = {"url": "same", "title": "report", "text": "Inventory"}
        with self.assertRaises(ValueError):
            with batch.evidence(self.save("dupe.json", [row, row])):
                self.fail("Duplicate URL accepted")
        file = self.save("hidden.jsonl", {"task_id": "n", "Question": "Count", "Final answer": "?"})
        self.assertEqual(len(batch.tasks({"GAIA": file})[0]), 1)
        with self.assertRaises(ValueError):
            batch.tasks({"GAIA": file}, labelled=True)


if __name__ == "__main__":
    unittest.main()
