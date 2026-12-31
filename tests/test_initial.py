"""Synthetic initial generation, with no running model or network access."""
from io import BytesIO
import json
import unittest
from unittest.mock import patch

from mscr.experiments import backend, dialogue, initial


def completion(reply):
    payload = {"choices": [dict(message=dict(content=reply), finish_reason="stop")],
               "usage": dict(total_tokens=100)}
    response = BytesIO(json.dumps(payload).encode())
    response.status = 200
    return response


class InitialTests(unittest.TestCase):
    def setUp(self):
        field = dict(kind="enum", identity=False, description="color", grammar="literal",
                     ops=["equal_to"], values=["blue", "green"])
        table = dict(revision="fixture", mode="exact", rows={"1": {"color": "blue"},
                                                            "2": {"color": "green"}})
        self.ctx = dialogue.context(dict(
            fields={"search": {"color": field}}, labels={"search": "item"},
            aliases={}, shared={}, display={"search": ["name", {"1": "Ink", "2": "Pen"}]},
            tables={"search": table}))
        self.row = dict(key="fixture", start="start-model", model="repair-model",
                        public=dict(operation="search", question="User: Find blue.",
                                    follow="User: Switch to green.", announcement=""))

    def run_local(self, first='{"color": "blue"}'):
        model = backend.LocalModel("http://127.0.0.1:8080", self.row["start"])
        with patch("mscr.experiments.backend.http.client.HTTPConnection") as connect:
            client = connect.return_value
            client.getresponse.side_effect = [completion(first), completion('{"color":"green"}')]
            checkpoint = initial.create(self.row, self.ctx, backend=model)
            payloads = [json.loads(call.args[2]) for call in client.request.call_args_list]
        calls = [dict(call, role=stage) for call, stage in zip(model.calls, "ab")]
        return checkpoint, dict(model=model.model, calls=calls), payloads

    def test_replay_matches_local_and_second_prompt_observes_first_receipt(self):
        result, replay, payloads = self.run_local()
        self.assertEqual(initial.create(self.row, self.ctx, replay=replay), result)
        self.assertEqual(result["pair"], dict(a=dict(color="blue"), b=dict(color="green")))
        self.assertEqual(result["invalid"], [])
        self.assertEqual(result["trace"]["a"]["event"]["version"], result["trace"]["b"]["parent"])
        self.assertEqual(result["trace"]["b"]["event"]["ids"], ["2"])
        self.assertEqual([v["tokens"] for v in result["bills"]], [100, 100])
        self.assertNotIn("Switch to", payloads[0]["messages"][1]["content"])
        self.assertIn("Switch to", payloads[1]["messages"][1]["content"])
        self.assertIn('"shown":["Ink"]', payloads[1]["messages"][1]["content"])
        for stage, payload in zip("ab", payloads):
            self.assertEqual(payload["seed"], backend.seed("common35", "start-model",
                                                           "fixture", "start", stage))
            self.assertEqual(payload["max_tokens"], 256)
            self.assertTrue(payload["grammar"])

    def test_invalid_first_reply_is_not_retried(self):
        result, replay, payloads = self.run_local("broken")
        self.assertEqual(initial.create(self.row, self.ctx, replay=replay), result)
        self.assertEqual(len(payloads), 2)
        self.assertEqual(result["invalid"], ["a"])
        self.assertEqual(result["pair"]["a"], {})

    def test_wrong_checkpoint_or_mixed_mode_is_rejected(self):
        _, replay, _ = self.run_local()
        with self.assertRaises(ValueError):
            initial.create(self.row, self.ctx)
        with self.assertRaises(ValueError):
            initial.create(self.row, self.ctx, backend=object(), replay=replay)
        self.row["public"]["follow"] = "User: Another request."
        with self.assertRaisesRegex(ValueError, "mismatch at b"):
            initial.create(self.row, self.ctx, replay=replay)


if __name__ == "__main__":
    unittest.main()
