"""The split and parser tests use numeric positions and synthetic inputs only."""

from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
import hashlib

from mscr.experiments.datasets import (
    COHORTS, NAMES, OPS, Position, Sources, build, extract, positions, prepare, read_tasks,
)
from mscr.experiments.datasets.pins import SHA256
from mscr.experiments.datasets.services import _bson, local_kvret


class SourceBuildTests(TestCase):
    def test_numeric_split(self):
        rows = list(positions())
        self.assertEqual(len(rows), 7075)
        self.assertEqual(len({(p.dataset, p.shard, p.offset) for p in rows}), 7075)
        self.assertEqual(Counter(NAMES[p.dataset] for p in rows),
                         dict(zip(NAMES, (3606, 676, 473, 1239, 466, 333, 132, 150))))
        self.assertEqual(Counter(COHORTS[p.cohort] for p in rows),
                         dict(zip(COHORTS, (300, 2020, 4325, 430))))
        held = [p for p in rows if p.cohort == 0]
        self.assertEqual(Counter(p.start for p in held), {0: 100, 1: 100, 2: 100})
        self.assertEqual(Counter(p.model for p in held), {0: 100, 1: 100, 2: 100})

    def test_hash_checked_before_parsing(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'CamRest676' / 'CamRest676.zip'
            path.parent.mkdir()
            path.write_bytes(b'placeholder')
            with self.assertRaisesRegex(ValueError, 'Content mismatch'):
                Sources(temp).file('CamRest676/CamRest676.zip')

    def test_synthetic_source_to_separate_reference(self):
        # A complete minimal ZIP with the same three-turn argument projection.
        turns = []
        for area in ('north', 'south'):
            intent = dict(act='inform', slots=[['area', area]])
            turns.append(dict(usr=dict(transcript=area, slu=[intent]), sys=dict(sent='Next?')))
        doc = dict(dialogue_id=1, dial=turns)
        name = 'CamRest676/CamRest676.zip'
        with TemporaryDirectory() as temp:
            path = Path(temp) / name
            path.parent.mkdir()
            rows = [dict(name='Example', area='south', food='fruit', pricerange='low')]
            with ZipFile(path, 'w') as archive:
                archive.writestr('CamRest676/CamRest676.json', json.dumps([doc]))
                archive.writestr('CamRest676/CamRestDB.json', json.dumps(rows))
            out = Path(temp) / 'prepared'
            with patch.dict(SHA256, {name: hashlib.sha256(path.read_bytes()).hexdigest()}):
                stats = prepare(temp, out, datasets=['CamRest676'], limit=1)
            self.assertEqual(stats['windows'], 1)
            target = json.loads((out / 'reference.jsonl').read_bytes())
            self.assertEqual(target['reference']['a']['receipt']['ids'], [])
            self.assertEqual(target['reference']['b']['receipt']['ids'], ['0000'])
            with patch.object(Path, 'open', autospec=True, side_effect=Path.open) as mocked:
                row, = read_tasks(out)
                self.assertTrue(all('reference' not in str(c.args) for c in mocked.call_args_list))
            self.assertEqual(row['key'], target['key'])
            self.assertNotIn('reference', row)
            self.assertNotIn('initial', row)
            _, world, _ = build(row)
            result = world.query(row['public']['operation'], {'area': 'south'})
            self.assertEqual(result, target['reference']['b']['receipt'])
            with self.assertRaises(FileExistsError):
                prepare(temp, out, datasets=['CamRest676'], limit=1)

    def test_local_service_uses_only_visible_table(self):
        p = Position(2, 0, 0, 0, 2, OPS.index('navigate_search'), 3, 8, 0, 0, 0)
        doc = dict(domains=['navigate'], turns=[
            dict(utterance='A park', state={'navigate': {'poi_type': 'park'}}),
            dict(utterance='One option', db_results={'navigate': [{'poi': 'A', 'poi_type': 'park'}]}),
            dict(utterance='A lake', state={'navigate': {'poi_type': 'lake'}}),
        ])
        public, args, _ = extract(p, doc, {})
        row = p.record('fixture', public)
        service = local_kvret(row['key'], p.op, doc)
        doc['turns'][2]['state']['navigate']['poi_type'] = 'another'
        self.assertEqual(service, local_kvret(row['key'], p.op, doc))
        _, world, _ = build(dict(row, service=service))
        self.assertEqual(world.query(p.op, args[0])['ids'], ['0000'])
        self.assertEqual(world.query(p.op, args[1])['ids'], [])

    def test_supported_bson_types(self):
        self.assertEqual(list(_bson(b'\x0c\x00\x00\x00\x10x\x00\x01\x00\x00\x00\x00')), [{'x': 1}])
        with self.assertRaises(ValueError):
            list(_bson(b'\x00\x00\x00\x00'))
