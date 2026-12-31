"""Offline tests for the appendix continuation scorer, using invented rows."""
import json
from pathlib import Path
import tempfile
import unittest

from mscr.experiments import gpqa


def panel():
    return [dict(window=n, endpoint=e, method=m, source="choice", choice="C", archived="pass")
            for e, m in gpqa.GROUPS for n in range(1, gpqa.N + 1)]


class GPQAReplayTests(unittest.TestCase):
    def test_full_archive_and_evidence_coverage(self):
        records = panel()
        labels = ["C"] * gpqa.N
        records[0].update(source="choice", choice="D", archived="fail")
        records[1].update(source="empty", choice=None, archived="fail")
        records[2].update(source="provider_invalid", choice=None, archived="provider_invalid")
        records[2 * gpqa.N].update(source="ledger", choice=None)
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "labels.json").write_text(json.dumps(labels), encoding="utf-8")
            (root / "continuations.jsonl").write_text(
                "\n".join(map(json.dumps, records)), encoding="utf-8")
            groups = gpqa.replay(root)
        first = groups[gpqa.GROUPS[0]]
        self.assertEqual(first["regraded"], gpqa.N - 2)
        self.assertEqual(first["terminal"], 2)
        self.assertEqual(first["pass"], gpqa.N - 3)
        self.assertEqual(first["fail"], 2)
        self.assertEqual(first["provider_invalid"], 1)
        self.assertEqual(groups[gpqa.GROUPS[2]]["ledger"], 1)

    def test_disagreement_or_loss_of_evidence(self):
        records = panel()
        labels = ["C"] * gpqa.N
        records[0]["choice"] = "A"
        with self.assertRaisesRegex(ValueError, "Independent score"):
            gpqa.audit(records, labels)
        records[0].update(choice=None, source="ledger")
        with self.assertRaisesRegex(ValueError, "Missing original"):
            gpqa.audit(records, labels)

    def test_no_duplicate_or_omitted_questions(self):
        records = panel()
        labels = ["C"] * gpqa.N
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            gpqa.audit([records[0], *records], labels)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            gpqa.audit(records[:-1], labels)

    def test_ledger_cannot_claim_a_recovered_answer(self):
        with self.assertRaisesRegex(ValueError, "Only a choice"):
            gpqa.grade(dict(source="ledger", choice="B", archived="pass"), "B")


if __name__ == "__main__":
    unittest.main()
