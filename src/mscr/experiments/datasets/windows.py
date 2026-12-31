"""Read public prefixes and private annotations separately from raw source turns."""

import ast
from dataclasses import dataclass
import re

from ...host import digest
from ..dialogue_service import normalize
from .services import MW_FIELDS
from .sources import COHORTS, MODELS, NAMES, OPS


@dataclass(frozen=True)
class Position:
    dataset: int
    shard: int
    offset: int
    first: int
    second: int
    operation: int
    cohort: int
    recipe: int
    start: int
    model: int
    recorded: int

    @property
    def op(self):
        return OPS[self.operation]

    def key(self, raw, public):
        """Recover the deterministic seed key used in each original sampling pass."""
        src = ('mw', 'cam', 'kv', 'cross', 'bitod', 'risa', 'jp', 'dstc')[self.dataset]
        domain = self.op
        a, b = self.first, self.second
        name = src + '-' + raw
        if self.recipe == 8:
            content = [' '.join(public[k].lower().split()) for k in ('question', 'announcement', 'follow')]
            return digest(['additional', 'KVRET', raw, domain, digest([domain, *content])])[:16]
        seed = (
            ['blind36', src, name, domain + ' / ' + domain],
            ['visibility36', name, domain],
            ['native37', name, domain, a, b],
            ['workflow39', name, domain, a, b],
            ['mscr41-v1', name, domain, a, b],
            ['mscr49-v1', name, domain, a],
            ['jp', raw, a],
            ['transfer54', src, raw, domain, [a, b]],
        )[self.recipe]
        return digest(seed)[:16]

    def record(self, raw, public):
        key = self.key(raw, public)
        return dict(key=key, dataset=NAMES[self.dataset], cohort=COHORTS[self.cohort],
                    model=MODELS[self.model], start=MODELS[self.start], public=public,
                    service_id=key if self.recipe == 8 else 'shared')


def _text(op, first, reply, follow):
    return dict(operation=op, question='User: ' + first, announcement=reply, follow='User: ' + follow)


def _history(turns):
    return '\n'.join(('User: ' if user else 'Assistant: ') + text for user, text in turns)


def _multi(p, doc):
    turns = doc['turns']
    service = p.op.removesuffix('_search')

    def state(index):
        frame = next(f for f in turns[index]['frames'] if f['service'] == service)
        slots = frame['state']['slot_values']
        args = {}
        for field in MW_FIELDS[service]:
            value = str((slots.get(service + '-' + field) or ['*'])[0]).lower()
            if value not in ('*', 'dontcare', ''):
                args[field] = value
        return args

    a, b = p.first, p.second
    lines = [(t['speaker'] == 'USER', t['utterance']) for t in turns[:b + 1]]
    public = dict(operation=p.op, question=_history(lines[:a + 1]), announcement=lines[a + 1][1],
                  follow=_history(lines[a + 2:]))
    return public, [state(a), state(b)], [None, None]


def _cam(p, doc):
    a, b = doc['dial'][:2]

    def extract(turn):
        return {k: v for action in turn['usr']['slu'] if action['act'] == 'inform'
                for k, v in action['slots'] if k in MW_FIELDS['restaurant'] and v != 'dontcare'}

    public = _text(p.op, a['usr']['transcript'], a['sys']['sent'], b['usr']['transcript'])
    return public, [extract(a), extract(b)], [None, None]


def _kv(p, doc):
    a, reply, b = doc['turns'][:3]
    domain = doc['domains'][0]

    def args(turn):
        return {k: str(v).strip().lower() for k, v in turn['state'].get(domain, {}).items()
                if v is not None and str(v).strip().lower() not in ('', '*', 'dontcare')}

    public = _text(p.op, a['utterance'], reply['utterance'], b['utterance'])
    return public, [args(a), args(b)], [None, None]


def _cross(p, doc):
    turns = doc['messages']
    lines = [(t['role'] != 'sys', ' '.join(t['content'].split())) for t in turns[:p.second]]
    public = dict(operation=p.op, question=_history(lines[:p.first]), announcement=lines[p.first][1],
                  follow='User: ' + lines[p.second - 1][1])
    states = [turns[n]['sys_state_init'][p.op] for n in (p.first, p.second)]
    args = [{k: v for k, v in s.items() if k != 'selectedResults' and v} for s in states]
    return public, args, [dict(picked=sorted(s.get('selectedResults', []))) for s in states]


def _bitod(p, doc):
    lines, queries = [], {}
    events = doc['Events']
    for i, event in enumerate(events):
        if event.get('Actions') == 'query':
            if event['API'] != p.op or len(lines) not in (p.first, p.second):
                continue
            state = {}
            for entry in event['Constraints']:
                for k, v in entry.items():
                    match = re.fullmatch(r'api\.(equal_to|not|at_least|one_of)\((.+)\)', str(v))
                    if not match or k in state:
                        raise ValueError('Unsupported predicate')
                    state[k] = match[2] if match[1] == 'equal_to' else v[4:]
            result = events[i + 1]
            witness = dict(count=result.get('TotalItems'), name=(result.get('Item') or {}).get('name'))
            queries[len(lines)] = state, witness
        elif event['Agent'] in ('User', 'Wizard') and event.get('Text', '').strip():
            lines.append((event['Agent'] == 'User', ' '.join(event['Text'].split())))
    public = dict(operation=p.op, question=_history(lines[:p.first]), announcement=lines[p.first][1],
                  follow='User: ' + lines[p.second - 1][1])
    args, witness = zip(queries[p.first], queries[p.second])
    return public, args, witness


def _risa(p, doc, service):
    turns = doc['dialogue']
    lines = []
    for t in turns[:p.first]:
        lines.extend([(True, t['user_utterance']), (False, t['system_utterance'])])
    a, b = (turns[i] for i in (p.first, p.second))
    public = dict(operation=p.op, question=_history(lines + [(True, a['user_utterance'])]),
                  announcement=a['system_utterance'], follow='User: ' + b['user_utterance'])

    def extract(turn):
        domain, = turn['turn_domain']
        args = {}
        for slot, raw in turn['belief_state']['inform slot-values'].items():
            if slot.startswith(domain + '-'):
                field = slot[len(domain) + 1:]
                values = service['fields'][p.op][field]['values']
                args[field], = [x for x in values if normalize(x) == normalize(raw)]
        ids = sorted(digest(ast.literal_eval(row))[:20] for row in turn['db_results'][1:])
        return args, dict(picked=ids, observed=True)

    args, witness = zip(extract(a), extract(b))
    return public, args, witness


def _jp(p, doc):
    turns = doc['turns']
    lines = [(t['speaker'] == 'USER', ' '.join(t['utterance'].splitlines()).strip())
             for t in turns[:p.second + 1]]
    public = dict(operation=p.op, question=_history(lines[:p.first + 1]), announcement=lines[p.first + 1][1],
                  follow='User: ' + lines[p.second][1])

    def extract(index):
        state = turns[index + 1]['dialogue_state']
        belief = state['belief_state']
        domain = belief['general']['active_domain']
        if domain + '_lookup' != p.op:
            raise ValueError('Domain mismatch')
        args = dict(city=belief['general']['city'], **belief[domain])
        return ({k: v for k, v in args.items() if v and v != 'dontcare'},
                sorted(state['db_result']['candidate_entities']))

    args, witness = zip(extract(p.first), extract(p.second))
    return public, args, witness


def _dstc(p, doc):
    labels, logs = doc['label.json'], doc['log.json']
    if labels['session-id'] != logs['session-id']:
        raise ValueError('Unpaired transcript and state')
    lines = []
    for turn, label in zip(logs['turns'][:p.first + 1], labels['turns']):
        lines.extend([(False, turn['output']['transcript']), (True, label['transcription'])])
    public = dict(operation=p.op, question=_history(lines),
                  announcement=logs['turns'][p.second]['output']['transcript'],
                  follow='User: ' + labels['turns'][p.second]['transcription'])
    args = [{k: v for k, v in labels['turns'][i]['goal-labels'].items() if v and v != 'dontcare'}
            for i in (p.first, p.second)]
    return public, args, [None, None]


def extract(position, doc, service):
    """Emit a visible prefix, two hidden argument maps, and optional logged evidence."""
    if position.dataset == 5:
        return _risa(position, doc, service)
    adapters = (_multi, _cam, _kv, _cross, _bitod, None, _jp, _dstc)
    return adapters[position.dataset](position, doc)


def reference(p, args, observed, world):
    """Build a separate scoring target. Materialize both result sets from the raw tables."""
    targets = {}
    for side, query, raw in zip('ab', args, observed):
        receipt = world.query(p.op, query)
        ids = receipt['ids']
        if not receipt['ok']:
            raise ValueError('Reference query failed')
        if p.cohort in (2, 3):
            witness = dict(observed=bool(p.recorded))
        elif p.dataset == 6:
            names = world.labels[p.op][1]
            if raw != sorted(names[k] for k in ids):
                raise ValueError('Logged result names differ from the source database')
            witness = dict(picked=ids, observed=True)
        elif p.recipe in (0, 1) or p.dataset == 7:
            witness = dict(picked=ids, observed=False)
        else:
            witness = raw
            if p.dataset == 3 and not set(witness['picked']) <= set(ids):
                raise ValueError('Selected entity missing from the result set')
            if p.dataset == 4 and (int(witness['count']) != len(ids) or
                                   [witness['name']] != receipt['view']['shown']):
                raise ValueError('BiToD result mismatch')
            if p.dataset == 5 and witness['picked'] != ids:
                raise ValueError('RiSAWOZ result mismatch')
        targets[side] = dict(args=query, receipt=receipt, witness=witness)
    return targets
