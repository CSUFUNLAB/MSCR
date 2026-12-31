"""Reconstruct the published dialogue windows from licensed local source files."""

from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json
from pathlib import Path

from .sources import COHORTS, MW, NAMES, OPS, Sources, documents
from .services import historical, local_kvret, transfer
from .windows import Position, extract, reference
from ..dialogue import context, load_services
from ..dialogue_service import World

ROOT = Path(__file__).resolve().parents[4]
SPLIT = ROOT / 'data_splits' / 'dialogue.csv'
CHECKSUM = 'ad1f29e1c44b7480a0e279c7f310ff701e37ea4f07c19d4b0e506240000821e3'


def positions():
    """Validate coordinates before opening source dialogues. All integers are zero based."""
    raw = SPLIT.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != CHECKSUM:
        raise ValueError('Position manifest checksum mismatch')
    seen = set()
    for row in csv.reader(raw.decode('ascii').splitlines()):
        p = Position(*map(int, row))
        point = (p.dataset, p.shard, p.offset)
        shards = len(MW) if p.dataset == 0 else 3 if p.dataset in (3, 4) else 1
        if (min(map(int, row)) < 0 or point in seen or p.shard >= shards or p.dataset >= len(NAMES)
                or p.first >= p.second or p.operation >= len(OPS) or p.cohort >= len(COHORTS)
                or p.recipe > 8 or p.start > 2 or p.model > 2 or p.recorded > 1):
            raise ValueError('Invalid or duplicate dialogue coordinate')
        seen.add(point)
        yield p


def _packed(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _compressed(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('wb') as stream:
        with gzip.GzipFile(fileobj=stream, filename='', mode='wb', mtime=0, compresslevel=5) as dest:
            for row in rows:
                dest.write((_packed(row) + '\n').encode('utf-8'))


def prepare(raw, out, *, datasets=None, limit=None):
    """Create service snapshots and visible tasks independently of model outputs."""
    if limit is not None and limit < 1:
        raise ValueError('Expected a positive per-dataset limit')
    requested = set(NAMES if datasets is None else datasets)
    if not requested or requested - set(NAMES):
        raise ValueError('Unknown or empty dataset list')
    target = Path(out).resolve()
    if target.is_relative_to(ROOT):
        raise ValueError('Keep licensed data outside this repository')
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        raise FileExistsError('Choose an empty output directory to avoid mixing experiments')
    inputs = Sources(raw)
    groups = defaultdict(list)
    counts = Counter()
    for p in positions():
        name = NAMES[p.dataset]
        if name not in requested or (limit is not None and counts[name] >= limit):
            continue
        counts[name] += 1
        groups[p.dataset, p.shard].append(p)

    selected = {i for i, _ in groups}
    common = historical(inputs, selected)
    rebuilt = transfer(inputs, selected)
    snapshots = {'held': {'shared': common}, 'hist': {'shared': common},
                 'rebuild': {'shared': rebuilt}, 'extra': {}}
    worlds = {'held': World(common), 'hist': World(common), 'rebuild': World(rebuilt)}
    tasks = defaultdict(list)
    unique = set()
    with (target / 'reference.jsonl').open('w', encoding='utf-8', newline='\n') as labels:
        for (dataset, shard), group in sorted(groups.items()):
            docs = documents(inputs, dataset, shard)
            for p in group:
                original, doc = docs[p.offset]
                cohort = COHORTS[p.cohort]
                public, args, witness = extract(p, doc, common)
                task = p.record(original, public)
                key = task['key']
                if key in unique:
                    raise ValueError('Repeated window')
                unique.add(key)
                if cohort == 'extra':
                    service = local_kvret(key, p.op, doc)
                    snapshots[cohort][key] = service
                    world = World(service)
                else:
                    world = worlds[cohort]
                goal = reference(p, args, witness, world)
                tasks[cohort].append(task)
                labels.write(_packed(dict(key=key, reference=goal)) + '\n')
            del docs
    for cohort, rows in tasks.items():
        _compressed(target / 'tasks' / (cohort + '.jsonl.gz'), sorted(rows, key=lambda r: r['key']))
        payload = dict(services=snapshots[cohort], roles={})
        _compressed(target / 'services' / (cohort + '.json.gz'), [payload])
    summary = dict(windows=len(unique), datasets=dict(counts), cohorts={k: len(v) for k, v in tasks.items()},
                   split=CHECKSUM, files=inputs.used, per_dataset_limit=limit)
    (target / 'manifest.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    return summary


def read_tasks(directory, cohort=None):
    """Yield only visible tasks and service snapshots. This does not open the scoring file."""
    root = Path(directory)
    manifest = json.loads((root / 'manifest.json').read_bytes())
    if cohort is not None and cohort not in manifest['cohorts']:
        raise ValueError('Unavailable cohort')
    for name in COHORTS if cohort is None else (cohort,):
        if name not in manifest['cohorts']:
            continue
        snapshots = load_services(root, name)['services']
        with gzip.open(root / 'tasks' / (name + '.jsonl.gz'), 'rb') as src:
            n = 0
            for line in src:
                row = json.loads(line)
                if row['cohort'] != name or set(row['public']) != {'question', 'announcement', 'follow', 'operation'}:
                    raise ValueError('Unexpected actor input schema')
                service = snapshots[row['service_id']]
                yield dict(row, service=service, fields=service['fields'][row['public']['operation']],
                           labels=service['labels'], shared=service['shared'], aliases=service['aliases'])
                n += 1
            if n != manifest['cohorts'][name]:
                raise ValueError('Missing or duplicate windows')


def build(row):
    """Return the candidate catalog, query provider and alias map for a fresh model run."""
    return context(row['service'])


def compare(root, archive):
    """Verify all source windows against a separately exported frozen dialogue archive."""
    root, archive = Path(root), Path(archive)
    summary = json.loads((root / 'manifest.json').read_bytes())
    if summary['windows'] != 7075:
        raise ValueError('Archive comparison requires the complete split')
    windows = observations = snapshots = 0
    for cohort in COHORTS:
        original = load_services(archive, cohort)['services']
        prepared = load_services(root, cohort)['services']
        if original != prepared:
            raise ValueError(f'{cohort} service snapshot mismatch')
        snapshots += len(original)
        with gzip.open(archive / 'tasks' / (cohort + '.jsonl.gz'), 'rb') as stream:
            index = {}
            for line in stream:
                item = json.loads(line)
                key = item['key']
                if key in index:
                    raise ValueError(f'{cohort} duplicate archived window')
                index[key] = item
        for row in read_tasks(root, cohort):
            old = index.pop(row['key'], None)
            fields = ('dataset', 'cohort', 'model', 'start', 'service_id', 'public')
            if not old or any(row[k] != old[k] for k in fields):
                raise ValueError(f'{cohort} visible input or model assignment mismatch')
            base = old['initial']
            world = build(row)[1]
            for side in 'ab':
                receipt = world.query(row['public']['operation'], base['pair'][side])
                if receipt != base['trace'][side]['event']:
                    raise ValueError(f'{cohort} checkpoint query mismatch')
                observations += 1
            windows += 1
        if index:
            raise ValueError(f'{cohort} missing archived windows')
    if windows != 7075:
        raise ValueError('Window count mismatch')
    return dict(matched_windows=windows, initial_reads=observations, service_snapshots=snapshots)
