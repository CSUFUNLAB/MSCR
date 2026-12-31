"""Local, read-only source access. Check every pinned file before parsing."""

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import tarfile
import zipfile

from ...host import digest
from .pins import SHA256

NAMES = ('MultiWOZ 2.2', 'CamRest676', 'KVRET', 'CrossWOZ', 'BiToD', 'RiSAWOZ', 'JMultiWOZ', 'DSTC2')
COHORTS = ('held', 'hist', 'rebuild', 'extra')
MODELS = ('qwen', 'phi', 'large')
MW = sorted(k for k in SHA256 if k.startswith('MultiWOZ/data/'))
OPS = (
    'hotel_search', 'restaurant_search', 'train_search', 'restaurant_lookup', 'navigate_search',
    'schedule_search', 'weather_search', '景点', '餐馆', '酒店', 'attractions_en_US_search',
    'hotels_en_US_search', 'restaurants_en_US_search', '旅游景点', '餐厅', '住宿酒店', '电脑',
    '电影', '电视剧', '汽车', '医院', '辅导班', '火车', '飞机', '天气', 'hotel_lookup',
    'attraction_lookup', 'shopping_lookup', 'restaurant',
)


def source_url(name):
    """Resolve the intended download location without making a network request."""
    if name not in SHA256:
        raise ValueError('Unknown input')
    raw = 'https://raw.githubusercontent.com/'
    special = {
        'CamRest676/CamRest676.zip': (
            'https://api.repository.cam.ac.uk/server/api/core/bitstreams/'
            'e15be918-187f-4ef4-be92-3c09f8e08296/content'
        ),
        'KVRET/kvret_conv.zip': raw + 'ConvLab/ConvLab-3/master/data/unified_datasets/kvret/data.zip',
        'JMultiWOZ/JMultiWOZ_1.0.zip': raw + 'nu-dialogue/jmultiwoz/master/dataset/JMultiWOZ_1.0.zip',
        'DSTC2/dstc2_test.tar.gz': 'https://github.com/matthen/dstc/releases/download/v1/dstc2_test.tar.gz',
        'DSTC2/cam.db': (
            raw + 'RunzheYang/MORL/68602002057762f0c5f318ecb9dddf36d0cc91ab/'
            'pydial/ontology/ontologies/CamRestaurants-dbase.db'
        ),
    }
    if name in special:
        return special[name]
    roots = {
        'MultiWOZ': 'budzianowski/multiwoz/fe0c8e65cfcd8462bd33c86e35f21addc84ca82b/',
        'CrossWOZ': 'thu-coai/CrossWOZ/df82c9fdff91b9b130f2d6b89110d3870ba6260e/',
        'BiToD': 'HLTCHKUST/BiToD/a9bd74de9eecdc3d875cb4ebf6a6beaf9c30c2ff/',
        'RiSAWOZ': 'terryqj0107/RiSAWOZ/1e2d3be2b25a0540519db1664a172d85ddd62b29/RiSAWOZ-data/',
    }
    dataset, relative = name.split('/', 1)
    return raw + roots[dataset] + relative


class Sources:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.used = {}

    def file(self, name):
        if name not in SHA256:
            raise ValueError(f'Unregistered asset {name}')
        path = self.root / name
        if name not in self.used:
            if not path.is_file():
                raise FileNotFoundError(f'Missing {name}. See docs/datasets.md.')
            with path.open('rb') as stream:
                actual = hashlib.file_digest(stream, 'sha256').hexdigest()
            if actual != SHA256[name]:
                raise ValueError(f'Content mismatch for {name}')
            self.used[name] = actual
        return path

    def json(self, name):
        return json.loads(self.file(name).read_bytes())

    def zipped(self, name, member):
        with zipfile.ZipFile(self.file(name)) as archive:
            data = archive.read(member)
        if name.startswith('CamRest676/'):
            data = b'\n'.join(line for line in data.splitlines() if not line.startswith(b'#'))
        return json.loads(data)


def documents(src, dataset, shard):
    """Return records in the exact order specified by the published position manifest."""
    if dataset == 0:
        return [(d['dialogue_id'], d) for d in src.json(MW[shard])]
    if dataset == 1:
        return [('cam%04d' % int(d['dialogue_id']), d)
                for d in src.zipped('CamRest676/CamRest676.zip', 'CamRest676/CamRest676.json')]
    if dataset == 2:
        return [(d['dialogue_id'], d)
                for d in src.zipped('KVRET/kvret_conv.zip', 'data/dialogues.json')]
    if dataset == 3:
        part = ('test', 'val', 'train')[shard]
        return sorted(src.zipped(f'CrossWOZ/data/crosswoz/{part}.json.zip', part + '.json').items())
    if dataset == 4:
        part = ('test', 'valid', 'train')[shard]
        docs = src.json(f'BiToD/data/en_{part}.json')
        return [(str(d['Dialogue_id']), d) for _, d in sorted(docs.items())]
    if dataset == 5:
        return [(d['dialogue_id'], d)
                for d in src.zipped('RiSAWOZ/source-data.zip', 'source-data/all_test600_new.json')]
    if dataset == 6:
        return sorted(src.zipped('JMultiWOZ/JMultiWOZ_1.0.zip', 'JMultiWOZ_1.0/dialogues.json').items())
    if dataset == 7:
        records = defaultdict(dict)
        with tarfile.open(src.file('DSTC2/dstc2_test.tar.gz')) as tar:
            for member in tar:
                directory, _, name = member.name.rpartition('/')
                if member.isfile() and name in ('label.json', 'log.json'):
                    with tar.extractfile(member) as stream:
                        records[digest(directory)][name] = json.load(stream)
        return sorted(records.items())
    raise ValueError('Unknown dataset index')
