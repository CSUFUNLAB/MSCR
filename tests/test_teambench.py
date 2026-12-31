"""Small synthetic checks. No archived TeamBench text is needed."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from mscr.experiments import teambench_roles as roles
from mscr.experiments.teambench import answer, select


class FileRecoveryTests(unittest.TestCase):
    def test_search_uses_observable_checks(self):
        selected, history = select("frozen", lambda scope, i: ("b" in scope, 7))
        self.assertEqual(selected, ("b",))
        self.assertEqual([scope for scope, *_ in history],
                         [("a", "b", "memo"), ("a", "b"), ("b",)])
        self.assertEqual(sum(tokens for _, _, tokens in history), 21)

    def test_rejected_anchor_exits(self):
        selected, probes = select("frozen", lambda scope, i: (False, 3))
        self.assertIsNone(selected)
        self.assertEqual(len(probes), 1)

    def test_bad_request_stops(self):
        with self.assertRaises(ValueError):
            answer({"request": "bad"}, "demo", "solver", "check", 0, 60)

    def test_answer_can_pass_while_review_is_missing(self):
        with TemporaryDirectory() as folder:
            w = Path(folder)
            docs = {"a.txt": "CLOUD-41", "b.txt": "CLOUD-41"}
            facts = dict(value="CLOUD-41", line=1)
            obj = dict(answer="CLOUD-41", evidence=[dict(doc=k, lines=[1, 1]) for k in docs])
            for name, value in dict(public=dict(docs=docs), a="CLOUD-41", b="CLOUD-41",
                                    proposal=facts, review=facts, memo="check").items():
                roles.write(w / name, value)
            roles.write(w / "answer.json", obj)
            roles.write(w / "attestation.json", roles.signed(w))
            roles.write(w / "lineage", roles.lineage(w))
            self.assertTrue(all(roles.checks(w).values()))
            roles.write(w / "review", roles.convert('{"value":"CLOUD-41","line":1} trailing text'))
            roles.write(w / "lineage", roles.lineage(w))
            self.assertTrue(roles.verify(obj, docs))
            self.assertFalse(roles.checks(w)["review"])


if __name__ == "__main__":
    unittest.main()
