import hashlib
import json
from collections import Counter


def _seal(rows, guard, ops):
    log = [(i, side, key) for i, (side, key) in enumerate(ops, 1)]
    payload = json.dumps([sorted(rows), guard, log], sort_keys=True, ensure_ascii=False,
                         separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(payload.encode('utf8')).hexdigest()


def _pairs(rows):
    if isinstance(rows, (str, bytes, dict)):
        raise ValueError('not a position sequence')
    out = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2 or not all(
                isinstance(i, str) and i for i in row):
            raise ValueError('unreadable operation')
        out.append(tuple(row))
    return out


def _check_state(before, target, grant, tx, edges, keys, issues):
    for pair in (before, target):
        if set(pair) != {'a', 'b'} or any(
                not isinstance(key, str) or not isinstance(value, str)
                for row in pair.values() for key, value in row.items()):
            raise ValueError('malformed state')
    fields = set().union(*(row for pair in (before, target) for row in pair.values()))
    if keys is not None and not fields <= set(keys):
        issues.append('undeclared_field')
    required = _pairs(grant)
    plan = set(required)
    if len(plan) != len(required):
        issues.append('duplicate_grant')
    links = {k for k in fields if before['a'].get(k) == before['b'].get(k)}
    positions = {(s, k) for s in 'ab' for k in before[s].keys() | target[s].keys()}
    positions.update(('b', k) for k in links if before['a'].get(k) != target['a'].get(k))
    if not plan <= positions:
        issues.append('invalid_grant')
    if tx.get('committed') is not True:
        issues.append('no_exposed_attempt')
    if not isinstance(tx['ops'], (tuple, list)) or not isinstance(tx['received'], (tuple, list)):
        raise ValueError('missing operation order')
    ops = _pairs(tx['ops'])
    if _pairs(tx['received']) != ops:
        issues.append('receipt_mismatch')
    if set(ops) - plan:
        issues.append('unauthorized_write')
    if any(s == 'protected' for s, _ in ops):
        issues.append('protected_write')
    if plan - set(ops):
        issues.append('missing_write')
    if len(set(ops)) != len(ops):
        issues.append('duplicate_write')

    index = {op: i for i, op in enumerate(ops)}
    parent_end = max((i for (s, _), i in index.items() if s == 'a'), default=-1)
    child_start = min((i for (s, _), i in index.items() if s == 'b'), default=len(ops))
    if parent_end >= child_start:
        issues.append('turn_order')
    for edge in edges:
        first, last = _pairs(edge)
        if first not in plan or last not in plan or first not in index or last not in index:
            issues.append('unbound_edge')
        elif index[first] >= index[last]:
            issues.append('dependency_order')

    guard = [tuple(row) for row in tx['guard']]
    clean = [('unchanged',)]
    if guard != clean:
        issues.append('protected_state')
    origin = []
    after = []
    visible = {'a': {}, 'b': {}}
    for k in fields:
        for s in 'ab':
            inherits = s == 'b' and k in links
            explicit = k in before[s] and not inherits
            if explicit:
                origin.append((s, k, before[s][k]))
            if (s, k) in plan:
                value = target[s].get(k)
                if value is not None or inherits:
                    after.append((s, k, value))
            elif inherits:
                value = visible['a'].get(k)
            else:
                value = before[s].get(k)
                if explicit:
                    after.append((s, k, value))
            if value is not None:
                visible[s][k] = value
    if visible != target:
        issues.append('insufficient_scope')
    if tx['final'] != target or tx['final'] != visible:
        issues.append('readback')
    if tx['start'] != _seal(origin, clean, []):
        issues.append('checkpoint_digest')
    if tx['end'] != _seal(after, guard, ops):
        issues.append('snapshot_digest')


def _check_services(expected, observed, issues):
    for s in 'ab':
        ref = expected[s]
        got = observed.get(s)
        if not isinstance(got, dict):
            issues.append('missing_event_' + s)
            continue
        if ref.get('ok') is not True or got.get('ok') is not True:
            issues.append('service_failure_' + s)
        if not ref.get('version') or got.get('version') != ref.get('version'):
            issues.append('version_' + s)
        if not all(isinstance(v.get('ids'), (list, tuple)) for v in (ref, got)):
            issues.append('missing_members_' + s)
            continue
        if s == 'a':
            same = ref == got
        else:
            same = (Counter(ref['ids']) == Counter(got['ids'])
                    and dict(ref, ids=None) == dict(got, ids=None))
        if not same:
            issues.append('event_mismatch_' + s)
    producer = expected['a']['version']
    if not producer or observed.get('parent') != producer:
        issues.append('consumer_dependency')
    if not producer or observed.get('receipt') != producer:
        issues.append('binding_receipt')


def audit(before, target, grant, tx, expected, observed, *, edges=(), keys=None):
    issues = []
    malformed = (KeyError, ValueError, TypeError, IndexError, AttributeError)
    try:
        _check_state(before, target, grant, tx, edges, keys, issues)
    except malformed:
        issues.append('unreadable_transaction')
    try:
        _check_services(expected, observed, issues)
    except malformed:
        issues.append('unreadable_services')
    return dict(ok=not issues, issues=list(dict.fromkeys(issues)))
