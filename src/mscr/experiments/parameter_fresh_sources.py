"""Read public parameter windows by source positions, without storing dialogue text."""
import csv
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import zipfile

from ..host import digest
from .parameter_fresh_pins import SHA256


def norm(x):
    return str(x).strip().lower()


def clean(args):
    return {k: norm(v) for k, v in args.items()
            if v is not None and norm(v) not in ('', '*', 'dontcare')}


def declaration(names, prefix=""):
    return {h: dict(description=prefix + h.replace('_', ' '), values=[]) for h in names}


def line(user, text):
    return ('User: ' if user else 'Assistant: ') + text


def sgd(record, schema):
    turns = record['turns']
    lines = [line(x['speaker'] == 'USER', x['utterance']) for x in turns]
    events = []
    for n, turn in enumerate(turns):
        for frame in turn['frames']:
            service = frame['service']
            slots, intents = schema[service]
            if turn['speaker'] == 'USER' and 'state' in frame:
                fields = {name: dict(description=name.replace('_', ' '),
                            values=sorted({norm(v) for v in f['possible_values'] if v != '*'}))
                          for name, f in slots.items() if f['is_categorical'] and f['possible_values']}
                values = frame['state']['slot_values']
                args = {h: values[h][0] for h in fields if values.get(h)}
                events.append((n + 1, service, fields, args))
            if turn['speaker'] == 'SYSTEM' and 'service_call' in frame:
                call = frame['service_call']
                intent = intents[call['method']]
                fields = {}
                for h in list(intent['required_slots']) + list(intent['optional_slots']):
                    prop = slots[h]
                    vs = prop['possible_values'] if prop['is_categorical'] else []
                    fields[h] = dict(description=prop['description'], values=list(map(norm, vs)))
                events.append((n, call['method'], fields, call['parameters']))
    return lines, events


def taskmaster(record, ontology):
    lines, events = [], []
    for turn in record['utterances']:
        lines.append(line(turn['speaker'].lower() == 'user', turn['text'].strip()))
        for call in turn.get('apis', []):
            name = call['name']
            args = ontology[name]['args']
            required, optional = args.get('all_of', []), args.get('any_of', [])
            fields = {h: dict(description=' '.join(reversed(h.split('.'))), values=[])
                      for h in required + ([] if 'attribute' in required else optional)}
            if 'attribute' in required:
                fields['attribute']['values'] = list(map(norm, optional))
            events.append((len(lines), name, fields, call['args']))
    return lines, events


def m2m(record, shard):
    names = ('date movie num_tickets theatre_name time' if '/sim-M/' in shard else
             'category date location meal num_people price_range rating restaurant_name time')
    fields = declaration(names.split())
    lines, events = [], []
    for turn in record['turns']:
        if 'system_utterance' in turn:
            lines.append(line(False, turn['system_utterance']['text']))
        lines.append(line(True, turn['user_utterance']['text']))
        args = {s['slot']: s['value'] for s in turn['dialogue_state']}
        events.append((len(lines), 'store_request', fields, args))
    return lines, events


def kvret(record):
    fields = declaration('agenda date event party room time'.split(), 'literal match ')
    lines = [line(i != 1, turn['utterance']) for i, turn in enumerate(record['turns'][:3])]
    events = [(i + 1, 'schedule_search', fields, record['turns'][i]['state']['schedule'])
              for i in (0, 2)]
    return lines, events


def crosswoz(record):
    lines, events = [], []
    for msg in record['messages']:
        if msg['role'] == 'sys':
            for name, obj in msg['sys_state_init'].items():
                fields = declaration(h for h in obj if h != 'selectedResults')
                events.append((len(lines), name, fields, {h: obj[h] for h in fields if obj[h]}))
        lines.append(line(msg['role'] != 'sys', ' '.join(msg['content'].split())))
    return lines, events


def queries(record, schemas, star):
    lines, events = [], []
    for event in record['Events']:
        role = event['Agent']
        action = event.get('Action' if star else 'Actions')
        if action == 'query':
            name = event['APIName' if star else 'API']
            args = {}
            for cond in event['Constraints']:
                for h, value in cond.items():
                    if star:
                        raw = re.fullmatch(r'api\.is_equal_to\((.*)\)', str(value))
                        try:
                            args[h] = json.loads(raw[1] if raw else value)
                        except (ValueError, TypeError):
                            args[h] = None
                    else:
                        raw = re.fullmatch(r'api\.(equal_to|not|at_least|one_of)\((.+)\)', str(value))
                        if raw:
                            args[h] = raw[2] if raw[1] == 'equal_to' else value[4:]
            events.append((len(lines), name, schemas.get(name, {}), args))
        elif role in ('User', 'Wizard') and event.get('Text', '').strip():
            if not star or action == 'utter' or (role == 'Wizard' and action == 'pick_suggestion'):
                lines.append(line(role == 'User', ' '.join(event['Text'].split())))
    return lines, events


def corpus(shard, path):
    """Yield one reader per dialogue. Loading labels is confined to preprocessing."""
    name = shard.split('/')[0]
    def read(k):
        return json.loads(path(k).read_bytes())
    if name == 'SGD':
        group = shard.split('/')[1]
        schema = {s['service_name']: ({h['name']: h for h in s['slots']},
                                       {i['name']: i for i in s['intents']})
                  for s in read('SGD/' + group + '/schema.json')}
        for d in read(shard):
            yield d['dialogue_id'].replace('/', '_'), lambda d=d: sgd(d, schema)
    if name == 'M2M':
        for d in read(shard):
            yield d['dialogue_id'], lambda d=d: m2m(d, shard)
    if name == 'Taskmaster-3':
        ontology = read('Taskmaster-3/ontology/apis.json')
        for d in read(shard):
            yield d['conversation_id'], lambda d=d: taskmaster(d, ontology)
    if name == 'KVRET':
        with zipfile.ZipFile(path(shard)) as z:
            for d in json.loads(z.read('data/dialogues.json')):
                yield d['dialogue_id'], lambda d=d: kvret(d)
    if name == 'CrossWOZ':
        with zipfile.ZipFile(path(shard)) as z:
            for k, d in sorted(json.loads(z.read('test.json')).items()):
                yield 'cross-' + k, lambda d=d: crosswoz(d)
    if name == 'BiToD':
        keys = defaultdict(set)
        for d in read('BiToD/data/en_valid.json').values():
            for e in d['Events']:
                if e.get('Actions') == 'query':
                    for item in e['Constraints']:
                        keys[e['API']].update(item)
        specs = {op: declaration(hs) for op, hs in keys.items()}
        for _, d in sorted(read(shard).items()):
            yield 'bitod-' + str(d['Dialogue_id']), lambda d=d: queries(d, specs, False)
    if name == 'STAR':
        with zipfile.ZipFile(path(shard)) as z:
            specs = {}
            for file in sorted(z.namelist()):
                if '/apis/apis/' in file and file.endswith('.json'):
                    props = {}
                    for item in json.loads(z.read(file))['input']:
                        if item['Type'] not in ('List', 'MultiSelect'):
                            h = item['Name']
                            desc = item.get('ReadableName', h) + ' (' + item['Type'] + ')'
                            props[h] = dict(description=desc, values=list(map(norm, item.get('Categories') or [])))
                    specs[Path(file).stem] = props
            for file in sorted(z.namelist()):
                if '/dialogues/' in file and file.endswith('.json'):
                    d = json.loads(z.read(file))
                    yield 'star-' + str(d['DialogueID']), lambda d=d: queries(d, specs, True)


def window(source, identity, lines, events, a, b):
    i, op, fields, before = events[a]
    j, second, after_fields, after = events[b]
    if op != second or fields != after_fields or i >= j or not lines[i].startswith('Assistant:'):
        raise ValueError('Inconsistent window boundaries')
    text = ['\n'.join(lines[:i]), lines[i].removeprefix('Assistant: ').strip(), '\n'.join(lines[i+1:j])]
    sig = digest([op, *[' '.join(x.lower().split()) for x in text]])
    key = digest(['additional', source, identity, op, sig])[:16]
    spec = dict(mode='参数提交', fields=fields, rows=[], display=None)
    public = dict(operation=op, question=text[0], announcement=text[1], follow=text[2])
    row = dict(key=key, dataset=source, fields=fields, public=public, revision=digest([key, spec]))
    return row, dict(a=clean(before), b=clean(after))


def source_url(name):
    """Only produce URLs. The caller must obtain the files under their licenses."""
    if name not in SHA256:
        raise ValueError('Unknown source')
    dataset, rel = name.split('/', 1)
    if dataset in ('CrossWOZ', 'BiToD', 'KVRET'):
        from .datasets.sources import source_url as dialogue_url
        return dialogue_url(name)
    if dataset == 'STAR':
        return 'https://codeload.github.com/RasaHQ/STAR/zip/refs/heads/master'
    roots = {
        'SGD': 'dstc8-schema-guided-dialogue/e852981ae34990f4358979625854259302feaa78/',
        'Taskmaster-3': 'Taskmaster/d92cb6af3005f1dc09c39e75e7daf4a04905e00b/TM-3-2020/',
        'M2M': 'simulated-dialogue/9c5752ffa60d00c58efe52ce2ec6a29f2c2bb47b/',
    }
    return 'https://raw.githubusercontent.com/google-research-datasets/' + roots[dataset] + rel


def rebuild(root, manifest):
    """Check each source once and validate each reconstructed window against its seal."""
    positions = defaultdict(dict)
    with Path(manifest).open(encoding='utf8', newline='') as f:
        for item in csv.DictReader(f):
            table = positions[item['shard']]
            index = int(item['index'])
            if index in table:
                raise ValueError('Duplicate dialogue index')
            table[index] = item
    verified = set()

    def path(name):
        if name not in SHA256:
            raise ValueError('Unregistered source')
        f = Path(root) / name
        if name not in verified:
            with f.open('rb') as fd:
                if hashlib.file_digest(fd, 'sha256').hexdigest() != SHA256[name]:
                    raise ValueError('Source checksum mismatch for ' + name)
            verified.add(name)
        return f

    for shard, table in positions.items():
        source = shard.split('/')[0]
        for index, (identity, reader) in enumerate(corpus(shard, path)):
            if index not in table:
                continue
            item = table.pop(index)
            if source == 'SGD':
                identity = item['group'] + '_' + identity
            row, target = window(source, identity, *reader(), int(item['a']), int(item['b']))
            if digest([row, target]) != item['check']:
                raise ValueError(f'Window mismatch at {shard}:{index}')
            yield row, target
        if table:
            raise ValueError('Unavailable index in ' + shard)
