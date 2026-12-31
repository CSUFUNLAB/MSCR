"""Tests for fresh parameter-only inference, independent of research archives."""
import csv
import gzip
import json
from pathlib import Path
import tempfile
import unittest

from mscr.experiments import parameter_fresh as experiment
from mscr.experiments import parameter_fresh_sources as sources


class Model:
    model = 'synthetic'

    def __init__(self):
        self.calls = []

    def text(self, system, user, *, seed, max_tokens, grammar):
        if 'frozen-answer' in system + user:
            raise AssertionError('Leaked archived checkpoint or response')
        reply = '{"color":"blue"}' if len(self.calls) < 2 else '{"color":"red"}'
        self.calls.append(dict(seed=seed, id=str(len(self.calls)), tokens=5,
                               finish='stop', reply=reply))
        return reply


def task():
    j = dict(question="User: Choose red.", announcement="Keeping the selection.",
             follow="User: Keep that color.", operation="preferences")
    fields = {"color": dict(description="color", values=["blue", "red"])}
    return dict(key='example', dataset='sample', public=j, fields=fields, revision='1',
                initial='frozen-answer', responses='frozen-answer')


class ParameterFreshTests(unittest.TestCase):
    def test_replaces_saved_calls_and_shares_the_checkpoint(self):
        model = Model()
        attempt = experiment.execute(task(), ('MSCR', 'Direct', 'Full'), model)
        self.assertEqual(attempt['before'], dict.fromkeys('ab', {'color': 'blue'}))
        self.assertEqual(len(model.calls), 8)
        for method, outcome in attempt['runs'].items():
            self.assertTrue(outcome['accepted'], method)
            self.assertEqual(outcome['pair'], dict.fromkeys('ab', {'color': 'red'}))
            self.assertEqual(outcome['tokens'], 10)
        self.assertEqual(model.calls[2]['seed'], model.calls[4]['seed'])
        self.assertEqual(model.calls[3]['seed'], model.calls[7]['seed'])

    def test_report_scores_both_steps_and_excludes_start_cost(self):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            with gzip.open(d / 'parameters.jsonl.gz', 'wt') as f:
                print(json.dumps(task()), file=f)
            with gzip.open(d / 'parameter_reference.json.gz', 'wt') as f:
                json.dump(dict(example=dict(a={'color': 'blue'}, b={'color': 'red'})), f)
            result = experiment.run(d, d / 'out', ('MSCR',), Model())
            self.assertEqual(result, dict(windows=1, attempts=1))
            with (d / 'out/parameter.csv').open() as f:
                row = next(csv.DictReader(f))
            self.assertEqual((row['passed'], row['failed'], row['tokens']), ('0', '1', '10'))

    def test_parameter_window_uses_only_the_selected_events(self):
        record = dict(turns=[
            dict(user_utterance=dict(text='Dinner'), dialogue_state=[dict(slot='meal', value='DINNER')]),
            dict(system_utterance=dict(text='Time?'), user_utterance=dict(text='Six'),
                 dialogue_state=[dict(slot='time', value='Six')]),
            dict(user_utterance=dict(text='Future turn'), dialogue_state=[])])
        row, target = sources.window('M2M', 'example', *sources.m2m(record, 'M2M/sim-R/test.json'), 0, 1)
        self.assertEqual(row['public']['announcement'], 'Time?')
        self.assertEqual(row['public']['follow'], 'User: Six')
        self.assertEqual(target, dict(a={'meal': 'dinner'}, b={'time': 'six'}))
        self.assertNotIn('Future turn', json.dumps(row))

    def test_author_controllers_required_before_any_calls(self):
        model = Model()
        with self.assertRaises(ValueError):
            experiment.run('unused', 'unused', ('DoVer',), model)
        self.assertEqual(model.calls, [])
