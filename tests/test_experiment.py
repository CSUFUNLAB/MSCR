"""Validate the standalone runner and separation between actions and grading."""
import csv
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import sys
import contextlib
import io

from test_dialogue import archive, write
from mscr.experiments.backend import LocalModel
from mscr.experiments import experiment


class RunnerTests(unittest.TestCase):
    def test_grade_after_execution(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive(root)
            with gzip.open(root/'tasks/held.jsonl.gz') as stream:
                record = json.load(stream)
            record.update(start='stub',dataset='Synthetic')
            write(root/'tasks/held.jsonl.gz',record)

            def run(color):
                dest = root / color
                write(root/'reference/held.json.gz', {'w':dict.fromkeys('ab',{'color':color})})
                argv = ['run_experiment.py','replay','--input',str(root),'--cohort','held',
                        '--methods','MSCR','--output',str(dest)]
                with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()):
                    experiment.main()
                with (dest/'held.csv').open(encoding='utf8') as f:
                    return next(csv.DictReader(f))

            x,y = run('green'),run('blue')
            self.assertEqual((x['fix'],y['harm']),('1','1'))
            self.assertEqual((x['proposal'],x['result']),(y['proposal'],y['result']))

    def test_loopback_only(self):
        for url in ('https://example.com/v1','http://127.0.0.1@example.com',
                    'http://127.0.0.1/v1/t','http://localhost/v1'):
            with self.assertRaises(ValueError):
                LocalModel(url,'fake')


if __name__ == '__main__':
    unittest.main()
