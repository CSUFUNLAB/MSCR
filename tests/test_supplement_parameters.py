"""Tests for the historical parameter-only workflow."""
import unittest

from mscr import candidate, host
from mscr.experiments import supplement as experiment
from mscr.experiments import supplement_arguments as policy


class ParameterTests(unittest.TestCase):
    def test_no_business_result_and_unresolved_rolls_back(self):
        op = "preferences"
        fields = {"color": dict(description="color", values=["blue", "red"])}
        world = experiment.Acknowledgements(op, "v1", fields)
        registry = host.Directory({op: ("__submission__", {})}, [op])
        j = dict(question="User: Choose red.", operation=op, announcement="",
                 follow="User: Keep that color.")
        base = candidate.checkpoint(j, dict.fromkeys("ab", {"color": "blue"}), registry, world.query)
        row = dict(public=j, initial=base, revision="v1", fields=fields)
        ctx = experiment.build(row)

        def ask(stage, frame, req):
            return {"color": "red"}

        packet = policy.recover(j, base, ctx[1].fields, ask, ctx[1].query, "both")
        packet.update(binding=registry.capture(j, packet["trace"]["a"]["event"]), visible=True)
        self.assertEqual(packet["trace"]["a"]["event"]["view"]["shown"], [])
        self.assertTrue(policy.validate(j, base, ctx[1].fields, packet, "both"))
        self.assertTrue(experiment.publish(j, base, packet, ctx))
        packet["invalid"].append("b")
        self.assertFalse(experiment.publish(j, base, packet, ctx))

    def test_rollback_is_separate_from_harm(self):
        target = {"a": {"color": "blue"}, "b": {"color": "red"}}
        old = dict(a={"color": " BLUE "}, b={"color": "RED"})
        new = dict(a={"color": "green"}, b=target["b"])
        for committed in (False, True):
            result = dict(pair=new, accepted=committed, tokens=10)
            scored = experiment.score(old, result, target)
            self.assertEqual(scored["harm"], int(committed))
            self.assertEqual(scored["rollback"], int(not committed))
            self.assertEqual(scored["passed"], 0)

    def test_calendar_must_have_an_anchored_year(self):
        fields = {"date": dict(values=[])}
        values = {"a": {"date": "2022-02-03"}, "b": {"date": "2022-02-03"}}
        j = dict(question="User: February 3.", announcement="", follow="User: In 2022.")
        self.assertEqual(policy.calendar_risks(fields, values, j),
                         {"a": {"date": "unanchored_year"}})
