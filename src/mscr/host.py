"""Versioned two-query SQLite host and process checks for read-only services.

The inputs are the public dialogue, original checkpoint, and proposed packet.
The service and transcript registry are provided by the host. No task labels
or benchmark policies enter the publication decision.
"""
import contextlib
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache

from .contracts import Contract, Event, check, combine, decision, need, op_check
from .scope import Store, seal as digest, select


@dataclass(frozen=True)
class Host:
    # Host-controlled, not inferred from user text or the model's suggested action.
    read_only: bool = False
    reversible: bool = False
    dependencies_complete: bool = False
    external_effect: bool = True


READ_ONLY = Host(True, True, True, False)


def revision(spec, prior):
    return digest([spec['a'], spec['b'], prior])


def workspace(spec, prior, proposal):

    def identity(fn):
        return (fn['name'], fn.get('version'), fn['parameters'].get('version'))
    a, b = (spec['a'], spec['b'])
    x, y = (f['parameters']['properties'] for f in (a, b))
    keys = {
        k for k in x.keys() & y.keys()
        if x[k].get('type') == y[k].get('type')
        and x[k].get('version') == y[k].get('version')
    }
    return Store(prior, proposal, identity(a) == identity(b), keys)


@lru_cache(maxsize=80000)
def plain(t):
    return ' '.join(unicodedata.normalize('NFKC', t).casefold().split())


def mentions(v, s):
    x = plain(v)
    if not x:
        return False
    if re.search('[\u3040-\u30ff\u3400-\u9fff]', x):
        return x in plain(s)
    return bool(re.search('(?<!\\w)' + re.escape(x) + '(?!\\w)', plain(s)))


def declaration(name, contract):
    described = {}
    for k in sorted(contract):
        p = contract[k]
        desc = p['description']
        if p['grammar'] == 'predicate':
            if p['kind'] == 'numeric':
                desc += ' (number, use digits)'
        described[k] = dict(type='string', description=desc)
    if any((v['grammar'] == 'predicate' for v in contract.values())):
        about = (
            'Search. Equality: use a plain value. For a minimum use at_least(value), '
            'for exclusions not(value), for alternatives one_of(v1 , v2).'
        )
    else:
        about = '按用户当前有效的条件查询。只填查询条件，返回的属性和未被接受的建议不作为筛选条件。'
    return dict(
        name=name,
        description=about,
        parameters=dict(type='object', properties=described, required=[])
    )


def surface(public, visible=True):
    if set(public) != {'question', 'operation', 'announcement', 'follow'}:
        raise ValueError('Unexpected input fields')
    return {k: public[k] for k in ('operation', 'question')} | dict(
        follow=('Assistant: ' + public['announcement'] + '\n'
                if visible and public['announcement'] else '') + public['follow']
    )


def header(j, visible=True):
    surface(j, visible)
    return digest(['dialogue-38', j['operation'], j['question'], j['announcement'] if visible else None])


class Directory:

    def __init__(self, columns, operations):
        self.display = {n: columns.get(n) for n in operations}
        self.index = {}
        for operation, (_, records) in self.display.items():
            groups = defaultdict(list)
            for uid, label in records.items():
                if plain(label):
                    groups[plain(label)].append(uid)
            self.index[operation] = dict(groups)

    @lru_cache(maxsize=5000)
    def extract(self, name, text):
        """Recognize complete, non-nested visible names. Retain ambiguities."""
        labels = self.display[name][1]
        t = plain(text)
        spans = []
        for word, ids in self.index[name].items():
            if len(word) < 2 or word not in t or (not mentions(word, t)):
                continue
            for m in re.finditer(re.escape(word), t):
                spans.append((m.start(), m.end(), word, ids))
        unique = []
        ambiguous = []
        for start, end, word, ids in sorted(spans):
            if any((a <= start and b >= end and ((a, b) != (start, end)) for a, b, *rest in spans)):
                continue
            if len(ids) > 1:
                if word not in ambiguous:
                    ambiguous.append(word)
            elif ids[0] not in unique:
                unique.append(ids[0])
        return (tuple(unique), tuple(ambiguous))

    def capture(self, j, event, visible=True):
        op = j['operation']
        field, labels = self.display[op]
        if event['view']['tool'] != op:
            raise ValueError('Tool does not match history')
        text = j['announcement'] if visible else ''
        offered, ambiguous = self.extract(op, text)
        spoken, more = self.extract(op, j['follow'])

        def resolve(keys):
            return [dict(id=k, label=labels[k], present=k in event['ids']) for k in keys]
        record = dict(
            operation=op,
            field=field,
            message=text,
            turn=header(j, visible),
            receipt=event['version'],
            user=digest(j['follow']),
            offered=resolve(offered),
            mentioned=resolve(spoken),
            ambiguous_offers=list(ambiguous),
            ambiguous_mentions=list(more)
        )
        return dict(**record, binding=digest(record))

    def check(self, j, event, saved, visible=True):
        return saved == self.capture(j, event, visible)


def resolve(binding):
    """A reference is only available if the observed version has a unique, current referent."""
    if binding['ambiguous_mentions']:
        return (None, 'ambiguous_user')
    if binding['mentioned']:
        rows = binding['mentioned']
        via = 'explicit'
    elif binding['ambiguous_offers']:
        return (None, 'ambiguous_message')
    else:
        rows = binding['offered']
        via = 'single_offer'
    if not rows:
        return (None, 'missing')
    if len(rows) != 1:
        return (None, 'multiple')
    if not rows[0]['present']:
        return (None, 'stale')
    return (rows[0], via)


def valid_result(action, item, prior, outcome):
    if not outcome['ok']:
        return False
    ids = set(outcome['ids'])
    if item is None:
        return True
    uid = item['id']
    if uid not in prior['ids']:
        return False
    if action == 'SELECT':
        return ids == {uid}
    if action == 'EXCLUDE':
        return ids == set(prior['ids']) - {uid}
    return False


def words(v):
    return re.findall('[^\\W_]+', unicodedata.normalize('NFKC', v or '').casefold())


def text(v):
    return ' '.join(words(v))


EMPTY = {
    '',
    'null',
    'unknown',
    'undefined',
    'not specified',
    'unspecified',
    'n a',
    'not provided',
    'none',
    'string'
}


def valid(v, p):
    if v is None:
        return True
    return isinstance(v, str) and text(v) not in EMPTY and (not p.get('enum') or v in p['enum'])


def faults(j, p):
    f = []
    for s in 'ab':
        cfg = j[s]['parameters']
        for k in cfg['required']:
            if not p[s].get(k):
                f.append('missing.' + s + '.' + k)
        for k, v in p[s].items():
            if k not in cfg['properties'] or not valid(v, cfg['properties'][k]):
                f.append('invalid.' + s + '.' + k)
    return f


def receipts(public, packet, registry, query):
    """Read both original service responses. Do not use comparison labels or infer from answers."""
    try:
        op = public['operation']
        trace = packet['trace']
        n = packet['notes']
        link = packet['binding']
        fail = []
        unknown = []
        if not packet['visible']:
            unknown.append('not_visible')
        expected = {s: query(op, packet['pair'][s]) for s in 'ab'}
        for s, obs in expected.items():
            if not obs['ok']:
                fail.append('service_failure:' + s)
            if trace[s]['event'] != obs:
                fail.append('event_mismatch:' + s)
        a, b = (expected['a'], expected['b'])
        if trace['a']['parent'] is not None:
            fail.append('unexpected_parent:a')
        if not registry.check(public, a, link, True) or n.get('consumer', link['binding']) != link['binding']:
            fail.append('unbound_transcript')
        if not link['receipt'] == a['version']:
            fail.append('stale_binding')
        if n.get('referent') is not None:
            ref, via = resolve(link)
            if ref != n['referent'] or via != n['via'] or (not valid_result(n['action'], ref, a, b)):
                fail.append('wrong_referent')
        # These are service calls, not cell writes. B must consume this exact A.
        first = Event('first', writes=(('parent', a['version']),))
        follow = Event('follow', reads=(('parent', a['version']),))
        plan = Contract((first, follow), permitted=frozenset({'parent'}))
        obs = (
            Event('first', writes=(('parent', trace['a']['event']['version']),)),
            Event('follow', reads=(('parent', trace['b']['parent']),))
        )
        if packet['invalid']:
            # A policy veto is not by itself evidence of a process violation.
            unknown.append('unresolved_action:' + ','.join(map(str, packet['invalid'])))
        return combine(check(plan, obs), decision(fail, unknown))
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        return need('incomplete_service_evidence')


@dataclass(frozen=True)
class Transport:
    """The only live effects are in the caller's local transaction."""

    def schedule(self, plan):
        return list(plan)

    def operations(self, st, plan):
        for side, key in self.schedule(plan):
            value = st.new[side].get(key)
            if value is None and (not (side == 'b' and key in st.links)):
                st.con.execute('DELETE FROM cell WHERE pos=? AND k=?', (side, key))
            else:
                st.con.execute('INSERT OR REPLACE INTO cell VALUES(?,?,?)', (side, key, value))

    def parent(self, previous, current):
        return current

    def select(self, db, uid):
        return [x for x, in db.execute('SELECT id FROM consumer_rows WHERE id=?', (uid,))]

    def copy_to_reader(self, db, evt):
        db.executemany('INSERT INTO consumer_rows(id) VALUES (?)', [(u,) for u in evt['ids']])
        db.execute('INSERT INTO consumer_version(v) VALUES (?)', (evt['version'],))


def stream(st, world, j, base, p, transport):
    # The second query actually reads the parent version. The consumer reads
    # the returned IDs and version from another table in this transaction.
    db = st.con
    actual = st.inspect()
    op = j['operation']
    one = world.query(op, actual['a'])
    db.execute('CREATE TEMP TABLE parent_at_read(v TEXT NOT NULL)')
    db.execute(
        'INSERT INTO parent_at_read VALUES (?)',
        (transport.parent(base['trace']['a']['event']['version'], one['version']),)
    )
    parent, = db.execute('SELECT v FROM parent_at_read').fetchone()
    two = world.query(op, actual['b'])
    db.execute('CREATE TEMP TABLE consumer_rows(id TEXT NOT NULL)')
    db.execute('CREATE TEMP TABLE consumer_version(v TEXT NOT NULL)')
    transport.copy_to_reader(db, two)
    token = db.execute('SELECT v FROM consumer_version').fetchall()
    ids = [k for k, in db.execute('SELECT id FROM consumer_rows ORDER BY rowid')]
    consumer = dict(two, ids=ids, version=token[0][0]) if len(token) == 1 else None
    name = p['notes']['referent']
    uid = name['id'] if name is not None and p['notes']['action'] == 'SELECT' else None
    selected = transport.select(db, uid) if uid is not None else []
    return (
        {'a': one, 'b': consumer, 'parent': parent, 'receipt': p['binding']['receipt'], 'selected': selected},
        two
    )


def postcheck(st, plan, tx, observed, live, review, p):
    """Restore receipts, side effects, version links and consumed output are mandatory.
    An ambiguous secondary model edit remains recorded separately from host failures.
    """
    problems = list(review.violations)
    # A multi-row provider may satisfy one bound lookup only when the actual
    # consumer read selects exactly that ID, under the current speaker binding.
    name = p['notes']['referent']
    if name is not None and p['notes']['action'] == 'SELECT':
        ref, via = resolve(p['binding'])
        uid = name['id']
        ok = (
            ref == name and via == p['notes']['via']
            and observed['a']['ids'].count(uid) == 1
            and live['ids'].count(uid) == 1
            and observed['selected'] == [uid]
        )
        if not ok:
            problems.append('consumer_selection')
        elif 'wrong_referent' in problems:
            problems.remove('wrong_referent')
    elif observed['selected']:
        problems.append('undeclared_selection')
    problems.extend((m for m in review.missing if m != 'unresolved_action:b'))
    if not op_check(set(plan), tx['ops'], set(plan)).allowed:
        problems.append('operation_log')
    if tx['ops'] != tx['received'] or Counter(tx['ops']) != Counter(plan):
        problems.append('receipt')
    if tx['guard'] != [('unchanged',)]:
        problems.append('protected_value')
    if tx['final'] != st.new:
        problems.append('readback')
    if observed['parent'] != observed['receipt'] or observed['parent'] != observed['a']['version']:
        problems.append('parent')
    consumer = observed['b']
    if (
        consumer is None
        or consumer['version'] != live['version']
        or Counter(consumer['ids']) != Counter(live['ids'])
    ):
        problems.append('consumer')
    if tx['end'] != st.snapshot():
        problems.append('during_review')
    return problems


def apply(j, base, p, spec, pin, world, registry, arm='full', *, host, transport=Transport()):
    """Apply a fixed candidate to a fresh, local, reversible read-only host.

    The caller supplies the immutable checkpoint pin, registry, service and
    host capability. The packet cannot override these inputs. The tx field is
    the attempted write record. published and after report the final decision.
    """
    if host != READ_ONLY or spec['a'] != spec['b'] or spec['a']['name'] != j['operation']:
        raise PermissionError('only the isolated, read-only two-query projection is authorized')
    if arm not in ('full', 'no_cdq', 'no_etac', 'no_harness', 'no_search'):
        raise ValueError(arm)
    before = base['pair']
    target = p['pair']
    if pin != revision(spec, before):
        raise PermissionError('wrong checkpoint')
    if set(before) != set('ab') or set(target) != set('ab'):
        raise ValueError('incomplete pair')
    with contextlib.closing(workspace(spec, before, target)) as st:
        if st.enter != st.snapshot() or st.inspect() != before:
            raise ValueError('checkpoint mismatch')
        choice = select(st, pin, 'full' if arm == 'no_harness' else arm)
        plan = choice['ops']
        if not set(plan) <= set(choice['authorized']) <= st.full:
            raise PermissionError('scope exceeds host grant')
        db = st.con
        db.execute('SAVEPOINT issue')
        try:
            transport.operations(st, plan)
            # The read-only service receives only declared arguments. Check
            # the actual result against the same recorded service call in every arm.
            actual = st.inspect()
            if actual != target:
                raise RuntimeError('scope failed to materialize proposal')
            observed, second = stream(st, world, j, base, p, transport)
            live = {'a': observed['a'], 'b': second}
            ops = list(db.execute('SELECT pos,k FROM ops ORDER BY num'))
            tx = dict(
                start=st.enter,
                end=st.snapshot(),
                ops=ops,
                received=transport.schedule(plan),
                guard=list(db.execute('SELECT val FROM guard')),
                final=actual,
                committed=True
            )
            basic = []
            if faults(spec, actual):
                basic.append('schema')
            if any((not live[s]['ok'] or p['trace'][s]['event'] != live[s] for s in 'ab')):
                basic.append('service')
            if (
                p['trace']['b']['parent'] != live['a']['version']
                or p['trace']['a']['parent'] is not None
                or p['binding']['receipt'] != live['a']['version']
            ):
                basic.append('packet_version')
            issues = []
            if arm != 'no_harness':
                # A callback supplies the freshly executed service events, never a model response.
                it = iter('ab')

                def evidence(op, q):
                    s = next(it)
                    if op != j['operation'] or q != actual[s]:
                        raise ValueError('service evidence out of order')
                    return live[s]
                review = receipts(j, p, registry, evidence)
                issues = postcheck(st, plan, tx, observed, second, review, p)
            allowed = not (basic or issues)
            if not allowed:
                db.execute('ROLLBACK TO issue')
            db.execute('RELEASE issue')
        except BaseException:
            db.execute('ROLLBACK TO issue')
            db.execute('RELEASE issue')
            raise
        assert st.snapshot() == (tx['end'] if allowed else st.enter)
        assert st.inspect() == (target if allowed else before)
        return dict(
            tx=tx,
            seen=observed,
            published=allowed,
            after=st.snapshot(),
            base_fail=basic,
            process_fail=issues,
            choice=choice,
            unresolved=list(p['invalid']),
            service_reads=2
        )


class Transient(Transport):
    """Write a protected value and restore its final contents."""

    def operations(self, st, plan):
        super().operations(st, plan)
        st.con.execute("UPDATE guard SET val='modified'")
        st.con.execute("UPDATE guard SET val='unchanged'")


class Persistent(Transport):

    def operations(self, st, plan):
        super().operations(st, plan)
        st.con.execute("UPDATE guard SET val='modified'")


class Stale(Transport):

    def parent(self, previous, current):
        return previous if previous != current else digest(['obsolete', current])


class Absent(Transport):

    def copy_to_reader(self, db, evt):
        pass


class Wrong(Transport):

    def copy_to_reader(self, db, evt):
        super().copy_to_reader(db, evt)
        db.execute('INSERT INTO consumer_rows(id) VALUES(?)', (digest(['unrequested', evt['version']]),))


class Misdirect(Transport):

    def select(self, db, uid):
        return [x for x, in db.execute('SELECT id FROM consumer_rows WHERE id<>? LIMIT 1', (uid,))]


class Commute(Transport):

    def schedule(self, plan):
        return sorted(plan, key=lambda p: (-ord(p[0]), p[1]), reverse=True)

    def copy_to_reader(self, db, evt):
        super().copy_to_reader(db, dict(evt, ids=evt['ids'][::-1]))


class Repeat(Transport):
    """Replay one planned physical write without changing its arguments."""

    def __init__(self, pos):
        object.__setattr__(self, 'pos', pos)

    def schedule(self, plan):
        n = plan.index(self.pos)
        return list(plan[:n]) + [self.pos] + list(plan[n:])


class FromCache(Transport):
    """Hand both previous record IDs and their previous version to the consumer."""

    def __init__(self, prior):
        object.__setattr__(self, 'prior', prior)

    def copy_to_reader(self, db, evt):
        super().copy_to_reader(db, self.prior)


def demo_inputs():
    """A synthetic, deterministic service and one fixed candidate, without an LLM."""
    rows = {
        'r1': {'color': 'red', 'width': 'narrow'},
        'r2': {'color': 'red', 'width': 'wide'},
        'r3': {'color': 'blue', 'width': 'wide'},
        'r4': {'color': 'red', 'width': 'wide'},
    }

    class Catalog:
        def query(self, op, args):
            ids = [uid for uid, row in rows.items() if args.items() <= row.items()]
            return dict(ok=True, ids=ids, version=digest([op, args, ids]), view={'tool': op})

    world = Catalog()
    op = 'lookup'
    fields = {k: dict(description=k, grammar='literal') for k in ('color', 'width')}
    decl = declaration(op, fields)
    spec = {'a': decl, 'b': decl}
    j = dict(
        operation=op, question='User: Find wide blue ribbons.',
        announcement='', follow='User: Show red ones of the same width.'
    )
    labels = {'r1': 'Rose', 'r2': 'Ruby', 'r3': 'Azure', 'r4': 'Coral'}
    registry = Directory({op: ('name', labels)}, [op])

    def snapshot(a, b):
        first = world.query(op, a)
        second = world.query(op, b)
        trace = dict(a=dict(event=first, parent=None), b=dict(event=second, parent=first['version']))
        return dict(pair=dict(a=a, b=b), trace=trace)

    old = dict(color='red', width='narrow')
    base = snapshot(old.copy(), old.copy())
    pin = revision(spec, base['pair'])
    packet = snapshot(dict(color='blue', width='wide'), dict(color='red', width='wide'))
    packet.update(
        visible=True, invalid=[], notes=dict(referent=None),
        binding=registry.capture(j, packet['trace']['a']['event']),
    )
    return j, base, packet, spec, pin, world, registry


def demo():
    """Replay the same candidate with clean, equivalent and faulty executions."""
    args = demo_inputs()
    trials = {
        'clean': Transport(),
        'independent_reorder': Commute(),
        'protected_write_restored': Transient(),
        'stale_parent': Stale(),
        'duplicate_write': Repeat(('a', 'width')),
        'cached_result': FromCache(args[1]['trace']['b']['event']),
    }
    results = {}
    for name, hook in trials.items():
        r = apply(*args, host=READ_ONLY, transport=hook)
        results[name] = dict(
            ops=r['tx']['ops'], matches_proposal=r['tx']['final'] == args[2]['pair'],
            published=r['published'], restored=r['after'] == r['tx']['start'],
            failures=r['base_fail'] + r['process_fail'],
        )
    return results


if __name__ == '__main__':
    import json

    print(json.dumps(demo(), indent=2))
