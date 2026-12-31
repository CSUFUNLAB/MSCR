"""Exercise paired control hooks with synthetic, in-memory SQLite snapshots."""
import unittest

from mscr import host
from mscr.experiments import controls


class ControlTests(unittest.TestCase):
    def test_original_interventions(self):
        _, rows, _ = controls.execute(host.demo_inputs(), original=True)
        by_control = {item["control"]: item for item in rows}
        for key in ("missing", "wrong", "parent", "protected", "transient"):
            trial = by_control[key]
            self.assertEqual(trial["violation"], 1)
            self.assertEqual(trial["harness"], 0)
            self.assertEqual(trial["rollback"], 1)
        self.assertEqual(by_control["transient"]["state"], 1)
        self.assertEqual(by_control["transient"]["writes"], 0)
        self.assertEqual(by_control["parent"]["version"], 1)

    def test_reordered_independent_writes_are_valid(self):
        _, rows, _ = controls.execute(host.demo_inputs(), original=False)
        by_control = {item["control"]: item for item in rows}
        commute = by_control["commute"]
        self.assertEqual(commute["violation"], 0)
        self.assertEqual(commute["harness"], 1)
        self.assertEqual(commute["strict"], 0)
        self.assertEqual(by_control["repeat"]["state"], 1)
        self.assertEqual(by_control["repeat"]["writes"], 0)
        self.assertEqual(by_control["stale_other"]["writes"], 1)
        self.assertEqual(by_control["stale_other"]["ids"], 0)
        self.assertEqual(by_control["clean"]["harness"], 1)
        levels, _ = controls.summarize([dict(item, cohort="extension") for item in rows])
        extension = {r["check"]: r for r in levels if r["cohort"] == "extension"}
        self.assertEqual(extension["harness"]["accepted_violations"], 0)
        self.assertEqual(extension["strict"]["rejected_reorders"], 1)
