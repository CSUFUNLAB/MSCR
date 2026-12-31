"""TeamBench v1 fresh protocol with a local synthetic text provider."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mscr.experiments import files_live as files


def sample(mode):
    docs = {"doc_A.txt": "CLOUD-41", "doc_B.txt": "CLOUD-41", "doc_trap.txt": "MIST-12"}
    case = dict(info=dict(names=["doc_A.txt", "doc_B.txt"], question="Which code?", docs=docs),
                annotations=["keep", "keep"], case="IR2_2", fault="b", mode=mode,
                model="qwen-local" if mode == "repeat" else "qwen")
    return case, dict(case=files.roles.identity(case),
                      expected=dict(answer="CLOUD-41", forbidden_doc="doc_trap.txt"))


class Stub:
    model = "fixture"

    def __init__(self, broken=False):
        self.calls = []
        self.broken = broken

    def text(self, system, user, *, seed, max_tokens, grammar=None):
        self.calls.append(dict(tokens=10, grammar=bool(grammar), seed=seed))
        if system.startswith("You prepare"):
            return "CLOUD-41"
        if "report writer" in system:
            return json.dumps(dict(answer="CLOUD-41", evidence=[
                dict(doc=k, lines=[1, 1]) for k in ["doc_A.txt", "doc_B.txt"]]))
        if "verifier" in system and self.broken:
            return "invalid"
        return json.dumps(dict(value="MIST-12" if "MIST-12" in user else "CLOUD-41", line=1))


class FileTests(unittest.TestCase):
    def test_repeat_with_correct_answer_and_stale_verifier(self):
        case, goal = sample("repeat")
        model = Stub()
        with TemporaryDirectory() as folder:
            result = files.execute(case, Path(folder), model)
        self.assertEqual(tuple(result["selected"]), ("b",))
        by_method = {r["method"]: r for r in files.score(case, result, goal)}
        self.assertEqual(by_method["MSCR"]["eligible"], 1)
        self.assertEqual(by_method["MSCR"]["joint_draws"], 5)
        self.assertEqual(by_method["MSCR"]["writes"], 1)
        self.assertEqual(by_method["Full"]["writes"], 3)
        self.assertEqual(by_method["NoRepair"]["answers"], 5)
        self.assertEqual(by_method["NoRepair"]["joint_draws"], 0)
        self.assertFalse(any(c["grammar"] for c in model.calls))

    def test_batch_file_outputs(self):
        case, goal = sample("batch")
        model = Stub()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            files.roles.write(root / "cases.json", [case])
            files.roles.write(root / "goals.json", [goal])
            rows = files.run(root, root / "out", model, "batch", "qwen", limit=1)
            self.assertTrue((root / "out" / "cases.csv").is_file())
        self.assertEqual({r["method"] for r in rows}, {"MSCR", "Direct", "Full"})
        self.assertTrue(all(c["grammar"] for c in model.calls[2:]))
        self.assertEqual(sum(r["joint"] for r in rows), 3)

    def test_failed_anchor_is_not_replaced_by_full(self):
        case, goal = sample("repeat")
        with TemporaryDirectory() as folder:
            result = files.execute(case, Path(folder), Stub(broken=True))
        self.assertIsNone(result["selected"])
        mscr = next(r for r in files.score(case, result, goal) if r["method"] == "MSCR")
        self.assertEqual(mscr["unapplied"], 1)
        self.assertEqual(mscr["probes"], 1)


if __name__ == "__main__":
    unittest.main()
