"""Choose native query edits from the checkpoint and a proposed query pair.

The isolated SQLite store supports a single parent A and one child B. A direct
solution uses verified source declarations. Missing declarations require an
isolated readback when the parent changes. Selection never publishes a write.
"""
import hashlib
import json
import sqlite3
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Bounds:
    universe: frozenset
    upper: frozenset
    mandatory: frozenset

    def __post_init__(self):
        if not self.mandatory <= self.upper <= self.universe:
            raise ValueError('inconsistent producer declaration')

    def domain(self, qualify):
        return self.upper if qualify else self.universe


def cell_bounds(before, goal, may_inherit, permitted):
    """Only A can alter a second cell indirectly. A child override can also preserve a value."""
    direct = {
        (s, k) for s in ('a', 'b') for k in before[s].keys() | goal[s].keys()
        if before[s].get(k) != goal[s].get(k)
    }
    parents = {k for s, k in direct if s == 'a'}
    # No child with a changing parent is assumed necessary before a readback.
    required = {(s, k) for s, k in direct if s == 'a' or k not in parents}
    upper = direct | {('b', k) for k in parents if k in may_inherit}
    return Bounds(frozenset(permitted), frozenset(upper), frozenset(required))


@dataclass(frozen=True)
class Check:
    ok: bool
    # Only for a probe of the mandatory set. A trusted adapter proves each residual
    # can be fixed by just one remaining provider in any superset.
    forced: frozenset = frozenset()


def seal(obj):
    body = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(body.encode('utf8')).hexdigest()


@dataclass(frozen=True)
class Fact:
    consumer: str
    field: str
    source: str
    version: str


@dataclass(frozen=True)
class Log:
    epoch: str
    rows: tuple


@dataclass(frozen=True)
class Authority:
    # Supplied by the host, never derived from a proposal or submitted with the log.
    epoch: str
    root: str
    allowed: frozenset
    isolated: bool
    field_local: bool
    can_observe: bool


def version(epoch, side, k, begin):
    return seal([epoch, side, k, k in begin[side], begin[side].get(k)])


def fields(before, after):
    return sorted(set().union(*(set(z[s]) for z in (before, after) for s in 'ab')))


def coverage(authority, log, before, goal):
    universe = authority.allowed
    if not authority.isolated or not authority.field_local:
        raise PermissionError('incompatible adapter')
    keys = fields(before, goal)
    if any((not isinstance(v, str) for z in (before, goal) for s in 'ab' for v in z[s].values())):
        raise ValueError('expected string-valued cells or absent keys')
    want = {(s, k) for s in 'ab' for k in keys}
    if not universe <= want:
        raise PermissionError('non-cell operation')

    def conservative(reason):
        # Even with missing evidence the known store structure gives a sound
        # lower bound. No potentially valid operation is excluded from the upper bound.
        lower = cell_bounds(before, goal, set(), universe).mandatory
        return (reason, Bounds(universe, universe, lower), None)
    if not isinstance(log, Log):
        return conservative('missing')
    if log.epoch != authority.epoch:
        return conservative('stale')
    rows = {}
    for fact in log.rows:
        if not isinstance(fact, Fact):
            return conservative('malformed')
        s, k, src = (fact.consumer, fact.field, fact.source)
        if (s, k) not in want or src not in ('a', 'b') or (s == 'a' and src != 'a'):
            return conservative('malformed')
        if (s, k) in rows:
            return conservative('conflict')
        if fact.version != version(log.epoch, src, k, before):
            return conservative('stale')
        if before[s].get(k) != before[src].get(k):
            return conservative('conflict')
        rows[s, k] = (src, fact.version)
    if set(rows) != want:
        return conservative('incomplete')
    if seal([log.epoch, [(s, k, *rows[s, k]) for s, k in sorted(rows)]]) != authority.root:
        return conservative('untrusted')
    linked = {k for k in keys if rows['b', k][0] == 'a'}
    return ('verified', cell_bounds(before, goal, linked, universe), linked)


def exact(before, goal, linked):
    plan = {('a', k) for k in before['a'].keys() | goal['a'].keys() if before['a'].get(k) != goal['a'].get(k)}
    plan |= {
        ('b', k) for k in fields(before, goal)
        if (goal['a'] if k in linked else before['b']).get(k) != goal['b'].get(k)
    }
    return frozenset(plan)


class Store:
    """One disposable SQLite database per checkpoint and proposed argument pair."""

    def __init__(self, old, target, linked, keys):
        self.before = old
        self.new = target
        self.names = sorted(set().union(*(set(z[s]) for z in [old, target] for s in 'ab')))
        self.links = {i for i in self.names if i in keys and linked and (old['a'].get(i) == old['b'].get(i))}
        # A missing override reads the live A. A present SQL NULL is an explicit removal.
        self.expected = {s: dict(target[s]) for s in 'ab'}
        self.con = sqlite3.connect(':memory:')
        self.con.executescript("""
        CREATE TABLE cell(pos TEXT, k TEXT, val TEXT, PRIMARY KEY(pos,k));
        CREATE TABLE ops(num INTEGER PRIMARY KEY,pos TEXT,k TEXT);
        CREATE TABLE guard(val TEXT);
        INSERT INTO guard VALUES('unchanged');
        """)
        for s in 'ab':
            for h, v in old[s].items():
                if s == 'b' and h in self.links:
                    continue
                self.con.execute('INSERT INTO cell VALUES(?,?,?)', (s, h, v))
        self.con.executescript("""
        CREATE TRIGGER addcell AFTER INSERT ON cell BEGIN INSERT INTO ops(pos,k) VALUES (NEW.pos,NEW.k);END;
        CREATE TRIGGER updatecell AFTER UPDATE ON cell BEGIN INSERT INTO ops(pos,k) VALUES (NEW.pos,NEW.k);END;
        CREATE TRIGGER cutcell AFTER DELETE ON cell BEGIN INSERT INTO ops(pos,k) VALUES (OLD.pos,OLD.k);END;
        CREATE TRIGGER guardcell AFTER UPDATE ON guard BEGIN INSERT INTO ops(pos,k) VALUES ('protected','guard');END;
        """)
        assert self.inspect() == old
        self.direct = {(s, i) for s in 'ab' for i in self.names if old[s].get(i) != target[s].get(i)}
        self.extended = self.direct | {('b', i) for s, i in self.direct if s == 'a' and i in self.links}
        self.full = self.extended | {(s, i) for s in 'ab' for i in set(old[s]) | set(target[s])}
        # Used by the exhaustive unit control only. The planner sees captured declarations.
        self.optimal = {('a', i) for s, i in self.direct if s == 'a'} | {
            ('b', i) for i in self.names
            if (target['a'].get(i) if i in self.links else old['b'].get(i)) != target['b'].get(i)
        }
        self.trials = []
        self.enter = self.snapshot()

    def inspect(self):
        a = {k: v for k, v in self.con.execute("SELECT k,val FROM cell WHERE pos='a'")}
        # This is a consumer, evaluated after parent writes. It must not see the proposal.
        b = {k: a[k] for k in self.links if k in a}
        for k, v in self.con.execute("SELECT k,val FROM cell WHERE pos='b'"):
            if v is None:
                b.pop(k, None)
            else:
                b[k] = v
        return dict(a=a, b=b)

    def snapshot(self):
        return seal([
            list(self.con.execute('SELECT * FROM cell ORDER BY pos,k')),
            list(self.con.execute('SELECT * FROM guard')),
            list(self.con.execute('SELECT * FROM ops ORDER BY num'))
        ])

    def execute(self, scope, probe=False, fault=''):
        self.con.execute('SAVEPOINT candidate')
        plan = sorted(scope)
        for n, (s, k) in enumerate(plan):
            v = self.new[s].get(k)
            if fault == 'omit' and n == 0:
                continue
            if v is None and (not (s == 'b' and k in self.links)):
                self.con.execute('DELETE FROM cell WHERE pos=? AND k=?', (s, k))
            else:
                self.con.execute('INSERT OR REPLACE INTO cell VALUES(?,?,?)', (s, k, v))
            if fault == 'repeat' and n == 0:
                self.con.execute('INSERT OR REPLACE INTO cell VALUES(?,?,?)', (s, k, v))
        if fault == 'outside':
            for v in ['transient', 'unchanged']:
                self.con.execute('UPDATE guard SET val=?', (v,))
        after = self.inspect()
        writes = list(self.con.execute('SELECT pos,k FROM ops ORDER BY num'))
        reasons = []
        if writes != plan or set(writes) - self.full:
            reasons.append('receipt')
        if self.con.execute('SELECT val FROM guard').fetchone()[0] != 'unchanged':
            reasons.append('protected')
        if after['a'] != self.new['a']:
            reasons.append('wrong_A')
        if after['b'] != self.new['b']:
            reasons.append('wrong_B')
        if reasons or probe:
            self.con.execute('ROLLBACK TO candidate')
            assert self.snapshot() == self.enter
        self.con.execute('RELEASE candidate')
        return dict(
            ok=not reasons,
            reasons=reasons,
            received=writes,
            after=seal(after),
            same_content=after == self.new
        )

    def close(self):
        self.con.close()


def capture(st, pin):
    if type(st) is not Store or not __debug__:
        raise TypeError('require the isolated Store')
    if st.snapshot() != st.enter or st.inspect() != st.before:
        raise RuntimeError('checkpoint drift')
    allowed = frozenset(st.full)
    epoch = seal([pin, st.enter, sorted(allowed)])
    visible = st.inspect()
    observed = {(s, k): v for s, k, v in st.con.execute('SELECT pos,k,val FROM cell')}
    facts = []
    for s in 'ab':
        for k in fields(st.before, st.new):
            src = 'a' if s == 'b' and k in st.links else s
            if s == 'b' and src == 'a' and ((s, k) in observed):
                raise RuntimeError('unexpected child override')
            if visible[s].get(k) != observed.get((src, k)):
                raise RuntimeError('inconsistent provider')
            facts.append(Fact(s, k, src, version(epoch, src, k, visible)))
    root = seal([epoch, [(r.consumer, r.field, r.source, r.version) for r in facts]])
    return (Authority(epoch, root, allowed, True, True, True), Log(epoch, tuple(facts)))


class Executor:

    def __init__(self, st, grant):
        self.st = st
        self.grant = grant
        self.trials = []

    def execute(self, plan, *, fault=''):
        st = self.st
        if not plan <= self.grant.allowed:
            raise PermissionError('outside authorization')
        if st.snapshot() != st.enter:
            raise RuntimeError('state changed')
        st.con.execute('SAVEPOINT experiment')
        try:
            # Retain the visible consumer state even if Store.execute immediately rolls back.

            class Mirror:

                def __getattr__(self, name):
                    return getattr(st, name)

                def inspect(self):
                    self.view = st.inspect()
                    return self.view
            meter = Mirror()
            rec = Store.execute(meter, set(plan), fault=fault)
            if rec['received'] != sorted(plan) or set(rec['reasons']) - {'wrong_A', 'wrong_B'}:
                raise RuntimeError('mismatching receipt or guard')
            if list(st.con.execute('SELECT val FROM guard')) != [('unchanged',)]:
                raise RuntimeError('protected field changed')
            if rec['after'] != seal(meter.view) or rec['ok'] != (st.new == meter.view):
                raise RuntimeError('inconsistent execution')
            if rec['ok'] and st.inspect() != st.new:
                raise RuntimeError('readback changed')
            return (rec, meter.view)
        finally:
            st.con.execute('ROLLBACK TO experiment')
            st.con.execute('RELEASE experiment')
            if st.snapshot() != st.enter:
                raise RuntimeError('trial leaked')

    def probe(self, plan, lower):
        rec, view = self.execute(plan)
        residual = frozenset()
        if lower and (not rec['ok']):
            if view['a'] != self.st.new['a']:
                raise RuntimeError('parent does not match')
            b = self.st.new['b']
            residual = frozenset(
                ('b', k) for k in view['b'].keys() | b.keys() if view['b'].get(k) != b.get(k)
            )
            if not residual or not residual <= self.grant.allowed - plan:
                raise PermissionError('unrepairable residual')
        self.trials.append(dict(
            received=[list(x) for x in rec['received']],
            ok=rec['ok'],
            after=rec['after'],
            required=[list(x) for x in sorted(residual)]
        ))
        return Check(rec['ok'], residual)


_COMBINATIONS = ('full', 'no_cdq', 'no_etac', 'none')


@dataclass(frozen=True)
class Domain:
    positions: frozenset
    sources: frozenset | None


def qualify(authority, log, before, goal):
    """The sole consumer of verified source declarations."""
    status, bounds, links = coverage(authority, log, before, goal)
    if status != 'verified':
        return Domain(authority.allowed, None)
    return Domain(bounds.upper, frozenset(links))


def readback_solution(before, goal, probe):
    """No dependency map, upper bound, authorization bitmap or store is passed here.

    Only A can affect B. Fix A and every B difference not downstream of an A change.
    For changed parents, an isolated observation determines missing B writes. This
    uses the two-level, field-local, single-writer host contract shared by all arms.
    """
    parents = {k for k in before['a'].keys() | goal['a'].keys() if before['a'].get(k) != goal['a'].get(k)}
    base = frozenset({('a', k) for k in parents} | {
        ('b', k) for k in before['b'].keys() | goal['b'].keys()
        if k not in parents and before['b'].get(k) != goal['b'].get(k)
    })
    if not parents:
        return (base, 'unchanged_parent')
    check = probe(base, True)
    if check.ok == bool(check.forced) or any((s != 'b' or k not in parents for s, k in check.forced)):
        raise RuntimeError('unexpected residual outside two-level local host')
    return (base | check.forced, 'isolated_read')


def solve(domain, before, goal, probe):
    if domain.sources is None:
        return readback_solution(before, goal, probe)
    return (exact(before, goal, domain.sources), 'declared_direct')


def _arm(arm, authority, log, before, goal, probe):
    if arm not in _COMBINATIONS:
        raise ValueError(arm)
    if not authority.isolated or not authority.field_local or (not authority.can_observe):
        raise PermissionError('unsupported host')
    use_cdq = arm in ('full', 'no_etac')
    use_solver = arm in ('full', 'no_cdq')
    if not use_cdq and log is not None:
        raise RuntimeError('declaration exposed to CDQ ablation')
    domain = qualify(authority, log, before, goal) if use_cdq else Domain(authority.allowed, None)
    if use_solver:
        plan, route = solve(domain, before, goal, probe)
    else:
        plan, route = (domain.positions, 'apply_bound')
    if not plan <= domain.positions <= authority.allowed:
        raise PermissionError('plan outside domain')
    return (plan, domain, route)


def _all_routes(st, pin, *, declarations=True):
    """Run isolated applications. No reference data, method scores or publication gate."""
    if not __debug__ or not pin:
        raise ValueError('requires checked checkpoint and assertions')
    grant, log = capture(st, pin)
    out = {}
    for name in _COMBINATIONS:
        observed = log if declarations and name in ('full', 'no_etac') else None
        e = Executor(st, grant)
        plan, domain, route = _arm(name, grant, observed, st.before, st.new, e.probe)
        if len(e.trials) > 1 or (name in ('no_etac', 'none') and e.trials):
            raise RuntimeError('unexpected scope probe')
        res, after = e.execute(plan)
        if st.snapshot() != st.enter or st.inspect() != st.before:
            raise RuntimeError('isolated execution escaped rollback')
        if bool(res['ok']) != (after == st.new) or res['received'] != sorted(plan):
            raise RuntimeError('inconsistent readback')
        ops = res['received']
        out[name] = dict(
            ok=int(res['ok']),
            positions=len(domain.positions),
            tests=len(e.trials),
            temp=sum((len(t['received']) for t in e.trials)),
            writes=len(ops),
            a=sum((s == 'a' for s, k in ops)),
            b=sum((s == 'b' for s, k in ops)),
            route=route,
            ops=ops,
            log=seal(ops),
            history=seal(e.trials),
            after=res['after']
        )
    return out


ARMS = ('full', 'no_cdq', 'no_etac')


def _forbidden(*args, **kwargs):
    raise RuntimeError('Execution search is disabled')


def _plan(st, pin, arm, declarations):
    if not __debug__ or not pin:
        raise ValueError('Requires a checked pin and assertions enabled')
    if arm not in (*ARMS, 'no_search'):
        raise ValueError(arm)
    grant, log = capture(st, pin)
    executor = Executor(st, grant)
    observed = log if declarations and arm != 'no_cdq' else None
    if arm == 'no_search':
        # Require a verified direct solution even when there is no parent edit.
        domain = qualify(grant, observed, st.before, st.new)
        if domain.sources is None:
            raise PermissionError('Direct route unavailable with unverified dependencies')
        ops, route = solve(domain, st.before, st.new, _forbidden)
        if route != 'declared_direct' or executor.trials:
            raise RuntimeError('Unexpected execution search')
    else:
        ops, domain, route = _arm(arm, grant, observed, st.before, st.new, executor.probe)
    if not ops <= domain.positions <= grant.allowed:
        raise PermissionError('Selection exceeds grant')
    if len(executor.trials) != int(route == 'isolated_read'):
        raise RuntimeError('Unexpected scope probe count')
    if st.snapshot() != st.enter or st.inspect() != st.before:
        raise RuntimeError('Probe escaped rollback')
    plan = sorted(ops)
    trials = executor.trials
    record = dict(
        ops=plan,
        authorized=sorted(domain.positions),
        positions=len(domain.positions),
        tests=len(trials),
        temp=sum((len(t['received']) for t in trials)),
        writes=len(plan),
        a=sum((s == 'a' for s, k in plan)),
        b=sum((s == 'b' for s, k in plan)),
        route=route,
        trials=trials,
        log=seal(plan),
        history=seal(trials)
    )
    return (record, executor)


def select(st, pin, arm='full', *, declarations=True):
    """Return a plan and probe evidence. Writes here are planned, not committed."""
    return _plan(st, pin, arm, declarations)[0]


def evaluate(st, pin, *, declarations=True):
    """Apply each candidate in isolation. All final writes roll back as well."""
    results = {}
    for arm in ARMS:
        plan, executor = _plan(st, pin, arm, declarations)
        rec, view = executor.execute(frozenset(plan['ops']))
        if st.snapshot() != st.enter or st.inspect() != st.before:
            raise RuntimeError('Isolated application escaped rollback')
        if rec['received'] != plan['ops'] or bool(rec['ok']) != (view == st.new):
            raise RuntimeError('Misreported application')
        results[arm] = dict(
            ok=int(rec['ok']),
            after=rec['after'],
            **{k: v for k, v in plan.items() if k not in ('authorized', 'trials')}
        )
    return results


def controls():
    """Exhaust both possible dependency settings on two values and an absent field."""
    import contextlib
    import itertools
    from collections import Counter
    from unittest.mock import patch

    def pair(x, y):
        return {s: {} if v is None else {'f': v} for s, v in zip('ab', (x, y))}
    count = Counter()
    for a, b, c, d in itertools.product([None, 'x', 'y'], repeat=4):
        for linked in (False, True):
            before, goal = (pair(a, b), pair(c, d))
            pin = seal([linked, before])
            with contextlib.closing(Store(before, goal, linked, {'f'})) as st:
                reference = _all_routes(st, pin)
                live = evaluate(st, pin)
                assert live == {arm: reference[arm] for arm in ARMS}
                sure = select(st, pin, 'no_search')
                assert sure['ops'] == live['full']['ops'] == live['no_cdq']['ops']
                assert sure['tests'] == live['full']['tests'] == 0
                assert live['no_cdq']['tests'] == int(a != c)
                assert live['no_etac']['ops'] == sorted(st.extended)
                assert sure['ops'] == sorted(st.optimal)
                with (
                    patch.object(sys.modules[__name__], 'qualify', _forbidden),
                    patch.object(sys.modules[__name__], 'exact', _forbidden),
                ):
                    fallback = select(st, pin, 'no_cdq')
                    assert fallback['ops'] == sure['ops']
                with patch.object(sys.modules[__name__], 'solve', _forbidden):
                    assert select(st, pin, 'no_etac')['ops'] == sorted(st.extended)
                try:
                    select(st, pin, 'no_search', declarations=False)
                except PermissionError:
                    count['unverified_declined'] += 1
                else:
                    raise AssertionError('Direct solution accepted without declarations')
                assert st.snapshot() == st.enter
                count['cases'] += 1
                count['probe_count'] += len(fallback['trials'])
                count['probe_writes'] += fallback['temp']
                count['extra_no_etac'] += live['no_etac']['writes'] - len(sure['ops'])
                # Actual SQLite publication in a disposable host after all isolated trials.
                rec = st.execute(set(sure['ops']))
                assert rec['ok'] and rec['received'] == sure['ops'] and (st.inspect() == goal)
    return dict(count)


if __name__ == '__main__':
    print(controls())
