"""Fixed-material replay with an entirely synthetic local callback."""
import unittest

from mscr.experiments.retrieval_agent import TABLE
from mscr.experiments.retrieval_fixed import run_case, _score
from mscr.experiments.retrieval_io import Roles


class FixedEvidenceTests(unittest.TestCase):
    def test_shared_checkpoint(self):
        def reply(system, user, *, seed, max_tokens, grammar, temperature):
            self.assertIn("There are three boxes of two.", user)
            if max_tokens == 384:
                return '{"work":"multiply","formula":"3*2","proposal":"6"}'
            if max_tokens == 256:
                return '{"answer":"6"}'
            return "Check the calculation"

        task = dict(id="test", q="How many?", material="There are three boxes of two.")
        outputs = run_case(task, Roles(66, text=reply))
        self.assertEqual(set(outputs), {"Initial", *TABLE})
        for method in TABLE:
            receipt = outputs[method]["commit"]["receipt"]
            self.assertEqual(receipt["start"], outputs["Initial"]["start"])
            self.assertTrue(receipt["committed"])
            self.assertEqual(receipt["final"]["b"]["answer"], "6")
        self.assertEqual(outputs["MSCR"]["proposal"]["reason"], "reuse_supported")

    def test_exact_math(self):
        self.assertEqual(_score("GSM-Plus", "$1,200", "1200"), 1.)
        self.assertEqual(_score("GSM-Plus", "3/4", "0.75"), 1.)
        self.assertEqual(_score("GSM-Plus", "None", "None"), 1.)
        self.assertEqual(_score("GSM-Plus", "", "None"), 0.)
        self.assertEqual(_score("GSM-Plus", "0.751", "0.75"), 0.)


if __name__ == "__main__":
    unittest.main()
