"""Offline execution audit for the two-query SQLite adapter.

The auditor consumes a host-verified checkpoint, proposed values, exact selected
operations and a captured attempt, before any publication/rollback decision.
The caller independently re-queries the services for expected events. No policy,
model, score, or reference-task code participates in this check.

This is an integrity check on the captured evidence. It cannot authenticate its
own inputs or establish that the user wanted a particular query.
"""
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
    # Independent reconstruction from visible pre-state. Missing B overrides
    # inherit A only when the two initial values (including absence) are equal.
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

    # The two turns form a barrier, but independent writes in a turn commute.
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
        # Compute the post-state field by field, independently of the order
        # in which the application chose to write commuting cells.
        for s in 'ab':
            inherits = s == 'b' and k in links
            explicit = k in before[s] and not inherits
            if explicit:
                origin.append((s, k, before[s][k]))
            if (s, k) in plan:
                value = target[s].get(k)
                # A SQL NULL override hides an inherited value after deletion.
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
    # Use the actual operation sequence, including any transient writes,
    # never its sorted version. Guard damage is checked separately above.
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
        # A is the exact producer event. B is an unordered readback of the
        # same members. Multiplicity matters, as do all ancillary fields.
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
    """Return a verdict on the exposed attempt independently of the gate.

    grant is the exact selected write set. tx carries committed=True, start,
    end, final, received, the ordered SQLite ops (side, key) and guard rows.
    expected maps a and b to fresh events. observed maps a and b to observed
    events plus parent and receipt to the actual B-parent and binding versions.
    Missing evidence fails closed. The gate may still roll the attempt back.
    """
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


def selftest():
    """Test the checker against direct SQLite captures of a small unrelated schema."""
    import sqlite3
    from contextlib import closing
    from copy import deepcopy

    old = dict(a={'x': 'one', 'y': 'two'}, b={'x': 'one', 'y': 'three'})
    new = dict(a={'x': 'four', 'y': 'five'}, b={'y': 'three'})
    x, y, b = ('a', 'x'), ('a', 'y'), ('b', 'x')
    plan = [x, y, b]
    expected = dict(a=dict(ok=True, version='va', ids=['p', 'q']),
                    b=dict(ok=True, version='vb', ids=['p', 'q'], view={'count': 2}))
    observed = dict(deepcopy(expected), parent='va', receipt='va')

    def capture(seq, temporary=False):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("""
                CREATE TABLE cell(s, k, v, PRIMARY KEY(s,k));
                INSERT INTO cell VALUES('a','x','one'),('a','y','two'),('b','y','three');
                CREATE TABLE guard(v);
                INSERT INTO guard VALUES('unchanged');
                CREATE TABLE log(n INTEGER PRIMARY KEY, s, k);
                CREATE TRIGGER writes AFTER INSERT ON cell BEGIN
                  INSERT INTO log(s,k) VALUES(NEW.s,NEW.k); END;
                CREATE TRIGGER touched AFTER UPDATE ON guard BEGIN
                  INSERT INTO log(s,k) VALUES('protected','guard'); END;
            """)

            def snapshot():
                data = [list(db.execute(sql)) for sql in
                        ('SELECT * FROM cell ORDER BY s,k', 'SELECT * FROM guard',
                         'SELECT * FROM log ORDER BY n')]
                return hashlib.sha256(json.dumps(data, separators=(',', ':')).encode()).hexdigest()
            start = snapshot()
            for s, k in seq:
                db.execute('INSERT OR REPLACE INTO cell VALUES(?,?,?)', (s, k, new[s].get(k)))
            if temporary:
                db.executescript("UPDATE guard SET v='bad'; UPDATE guard SET v='unchanged';")
            return dict(start=start, end=snapshot(), final=new if seq else old, committed=True,
                        ops=list(db.execute('SELECT s,k FROM log ORDER BY n')), received=seq,
                        guard=list(db.execute('SELECT * FROM guard')))

    good = capture(plan)
    n = 0

    def check(issue=None, tx=good, obs=observed, grant=plan, goal=new, **opts):
        nonlocal n
        got = audit(old, goal, grant, tx, expected, obs, **opts)
        if got['ok'] != (issue is None) or (issue and issue not in got['issues']):
            raise AssertionError((issue, got))
        n += 1
    check()
    check(tx=capture([]), grant=[], goal=old)
    check(tx=capture([y, x, b]))
    check('dependency_order', tx=capture([y, x, b]), edges=[(x, y)])
    check('turn_order', tx=capture([b, x, y]))
    check('duplicate_write', tx=capture([x, y, b, b]))
    check('missing_write', tx=capture([x, y]))
    check('protected_write', tx=capture(plan, True))
    check('unauthorized_write', grant=[x, y])
    check('insufficient_scope', grant=[x, y], tx=capture([x, y]))
    check('receipt_mismatch', tx=dict(good, received=[x, y]))
    check('protected_state', tx=dict(good, guard=[('bad',)]))
    check('snapshot_digest', tx=dict(good, end='wrong'))
    check('checkpoint_digest', tx=dict(good, start='wrong'))
    check('readback', tx=dict(good, final=old))
    check('undeclared_field', keys={'x'})
    check('unreadable_transaction', tx={})
    check('missing_event_b', obs=dict(observed, b=None))
    check('consumer_dependency', obs=dict(observed, parent='old'))
    check('binding_receipt', obs=dict(observed, receipt=None))
    check('version_b', obs=dict(observed, b=dict(expected['b'], version='bad')))
    check('service_failure_a', obs=dict(observed, a=dict(expected['a'], ok=False)))
    check('event_mismatch_b', obs=dict(observed, b=dict(expected['b'], ids=['q', 'q'])))
    check('event_mismatch_b', obs=dict(observed, b=dict(expected['b'], view={})))
    check(obs=dict(observed, b=dict(expected['b'], ids=['q', 'p'])))
    return n


if __name__ == '__main__':
    print('Independent execution checks passed', selftest())
