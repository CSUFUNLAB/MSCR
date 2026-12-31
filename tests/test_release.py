"""Check the public execution path on generated inputs."""
import unittest

from examples.candidate_demo import build_example, field
from mscr import audit, comparison, host
from mscr.candidate import Catalog


class EndToEnd(unittest.TestCase):
    def test_independent_audit(self):
        self.assertEqual(audit.selftest(), 25)

    def test_same_candidate_different_handoff(self):
        ex = build_example()
        target = {"a": {"color": "red"}, "b": {"color": "red", "size": "large"}}
        self.assertEqual(ex["p"]["pair"], target)
        old = ex["base"]["trace"]["b"]["event"]
        for transport, expected in [(host.Transport(), True), (host.Commute(), True),
                                    (host.FromCache(old), False), (host.Persistent(), False)]:
            attempt = host.apply(**ex, transport=transport)
            score = comparison.score_attempt(ex["j"], ex["base"], ex["p"], attempt,
                                             target, ex["world"].query)
            self.assertEqual(attempt["choice"]["ops"], [("a", "color")])
            self.assertTrue(score["task"])
            self.assertEqual(score["joint"], expected)
            self.assertEqual(score["audit"]["ok"], expected)
            if not expected:
                self.assertEqual(attempt["after"], attempt["tx"]["start"])

    def test_reference_interface(self):
        ex = build_example()
        packets = {"MSCR": ex.pop("p")}
        schema = {"color": field("color", ["red", "blue"]), "size": field("size", ["small", "large"])}
        cat = Catalog({ex["j"]["operation"]: schema}, ex["registry"])
        for method in ("Direct", "Full"):
            def reply(s, frame, request):
                self.assertEqual("Draft " in request[1], method == "Direct")
                return {"color": "red", "size": "large" if s == "b" else None}
            packets[method] = comparison.reference(ex["j"], ex["base"], cat, reply,
                                                     ex["world"].query, method=method)
        capability = ex.pop("host")
        out = comparison.publish_all(**ex, packets=packets, capability=capability)
        self.assertEqual(len(out), 3)
        self.assertTrue(all(x["published"] for x in out.values()))
        self.assertEqual(len({x["after"] for x in out.values()}), 1)
