"""Dependency and receipt contracts. The reference order is only a display order.

Resource versions are supplied by a trusted adapter. The plan and permissions are
host inputs, never recovered from the trace under review. No model or judge imports.
"""
import json
from dataclasses import dataclass
from collections import Counter, defaultdict
from itertools import combinations


@dataclass(frozen=True)
class Event:
    name: str
    reads: tuple = ()
    writes: tuple = ()
    effects: tuple = ()


@dataclass(frozen=True)
class Contract:
    events: tuple
    edges: tuple = ()
    initial: tuple = ()
    permitted: frozenset = frozenset()
    protected: frozenset = frozenset()
    effects: frozenset = frozenset()
    complete: bool = True


@dataclass(frozen=True)
class Decision:
    state: str
    violations: tuple = ()
    missing: tuple = ()

    @property
    def allowed(self):
        return self.state in ('pass', 'equivalent')

    def as_dict(self):
        return dict(state=self.state, violations=list(self.violations), missing=list(self.missing))


def decision(fail=(), unknown=(), changed=False):
    f = tuple(dict.fromkeys(fail))
    u = tuple(dict.fromkeys(unknown))
    return Decision('reject' if f else 'review' if u else 'equivalent' if changed else 'pass', f, u)


def combine(*parts):
    return decision(
        [v for p in parts for v in p.violations],
        [v for p in parts for v in p.missing],
        any((p.state == 'equivalent' for p in parts))
    )


def need(reason):
    return decision(unknown=(reason,))


def deny(reason):
    return decision(fail=(reason,))


def check(contract, observed, *, complete=True):
    """Check exact required events and necessary edges. Never infer trust from final values."""
    try:
        return _check(contract, tuple(observed), complete)
    except (AttributeError, KeyError, ValueError, TypeError, IndexError):
        return need('unreadable_evidence')


def _check(c, obs, complete):
    fail = []
    unknown = []
    expected = {e.name: e for e in c.events}
    initial = dict(c.initial)
    if len(expected) != len(c.events) or len(initial) != len(c.initial):
        return need('ambiguous_contract')
    if not c.complete:
        unknown.append('incomplete_dependencies')
    if not complete:
        unknown.append('incomplete_receipts')
    deps = {n: set() for n in expected}
    writers = defaultdict(list)
    initial_reads = defaultdict(list)
    sources = {}
    hazards = defaultdict(list)
    for k, v in c.initial:
        if v is None:
            unknown.append('missing_initial_version:' + k)
    for e in c.events:
        if not isinstance(e.name, str) or not e.name:
            return need('unbound_event')
        if any((len(dict(p)) != len(p) for p in (e.reads, e.writes))):
            return need('ambiguous_access:' + e.name)
        if set(e.effects) - c.effects:
            return deny('unlicensed_effect:' + e.name)
        if len(set(e.effects)) != len(e.effects):
            return need('ambiguous_effect:' + e.name)
        for k, v in e.writes:
            if k in c.protected or k not in c.permitted:
                return deny('unlicensed_write:' + k)
            if v is None:
                unknown.append('missing_write_version:' + k)
            if (k, v) in sources or (k in initial and initial[k] == v):
                return need('ambiguous_version:' + k)
            writers[k].append(e.name)
            sources[k, v] = e.name
        for effect in e.effects:
            hazards[effect].append(e.name)
    for first, last in c.edges:
        if last not in deps or first not in deps:
            return need('unbound_dependency')
        deps[last].add(first)
    for e in c.events:
        for key, v in e.reads:
            if v is None:
                unknown.append('unspecified_read:' + key)
            elif (key, v) in sources:
                deps[e.name].add(sources[key, v])
            elif key in initial and initial[key] == v:
                initial_reads[key].append(e.name)
            else:
                unknown.append('unknown_producer:' + e.name + '/' + key)
    for key, readers in initial_reads.items():
        for writer in writers[key]:
            deps[writer].update((r for r in readers if r != writer))
    # A declared data race is not evidence of a legal permutation.
    done = {}
    remain = set(deps)
    while remain:
        ready = {s for s in remain if deps[s] <= done.keys()}
        if not ready:
            return need('cyclic_contract')
        for s in ready:
            done[s] = deps[s].union(*(done[d] for d in deps[s]))
        remain -= ready
    for group in (writers, hazards):
        for k, ids in group.items():
            for a, b in combinations(ids, 2):
                if a not in done[b] and b not in done[a]:
                    unknown.append('unordered_effect:' + k)
    counts = Counter((e.name for e in obs))
    for name in expected:
        if name not in counts:
            (fail if complete else unknown).append('missing_event:' + name)
    state = dict(initial)
    seen = set()
    for e in obs:
        name = e.name
        if name in seen:
            fail.append('duplicate_event:' + name)
        for k, v in e.writes:
            if k in c.protected:
                fail.append('protected_write:' + k)
            if k not in c.permitted:
                fail.append('unauthorized_write:' + k)
        if set(e.effects) - c.effects:
            fail.append('unauthorized_effect:' + name)
        if name not in expected:
            fail.append('unexpected_event:' + name)
            continue
        for before in sorted(deps[name] - seen):
            if before in counts or complete:
                fail.append('dependency:' + before + '->' + name)
        required = expected[name]
        for values, want, kind in ((e.reads, required.reads, 'read'), (e.writes, required.writes, 'write')):
            if len(dict(values)) != len(values):
                fail.append('duplicate_' + kind + ':' + name)
            for key in set(dict(want)) - set(dict(values)):
                (fail if complete else unknown).append('missing_' + kind + ':' + name + '/' + key)
            for key, v in values:
                if key not in dict(want):
                    fail.append('unexpected_' + kind + ':' + name + '/' + key)
                    continue
                if v is None:
                    unknown.append('missing_' + kind + '_version:' + name + '/' + key)
                    continue
                if dict(want)[key] is not None and v != dict(want)[key]:
                    fail.append(('wrong_effect:' if kind == 'write' else 'wrong_version:') + name + '/' + key)
        if Counter(e.effects) != Counter(required.effects):
            fail.append('external_effect:' + name)
        for key, v in e.reads:
            if v is None:
                continue
            if key not in state:
                unknown.append('unobserved_source:' + key)
            elif state[key] is not None and state[key] != v:
                (fail if complete else unknown).append('stale_read:' + name + '/' + key)
        state.update(e.writes)
        seen.add(name)
    return decision(fail, unknown, tuple(expected) != tuple((e.name for e in obs)))


def check_state(contract, observed, initial, final, *, complete=True):
    """Use trusted version maps for resources the contract promises to preserve.
    Keys without declared writes cannot be added, dropped or modified.
    """
    seq = tuple(observed)
    v = check(contract, seq, complete=complete)
    if initial is None or final is None:
        return combine(v, need('missing_readback'))
    if not isinstance(initial, dict) or not isinstance(final, dict):
        return combine(v, need('unreadable_readback'))
    if not v.allowed:
        return v
    issues = []
    unknown = []
    for key, required in contract.initial:
        if key not in initial:
            unknown.append('unobserved_initial:' + key)
        elif required != initial[key]:
            issues.append('wrong_checkpoint:' + key)
    target = dict(initial)
    for e in seq:
        target.update(e.writes)
    for key in sorted(set(target) | set(final) | set(contract.protected)):
        if key not in target and key not in final:
            unknown.append('unobserved_protected:' + key)
        elif key not in final or key not in target or final[key] != target[key]:
            issues.append(('protected_state:' if key in contract.protected else 'wrong_readback:') + key)
    return combine(v, decision(issues, unknown))


def last_step_diagnosis(found, reference, *, exact, ordered=None, required=None):
    """Offline reference comparison. A benchmark discrepancy alone is not an incident."""
    if found is None or reference is None:
        return ('missing_observation', 'review')
    left, right = (Counter(found), Counter(reference))
    if not left and (not right) and (not exact):
        return ('empty_arguments', 'review')
    if left == right:
        if list(found) == list(reference):
            return ('match', 'pass')
        if ordered is None:
            return ('order_unspecified', 'review')
        if not ordered:
            return ('same_members', 'equivalent')
        code = 'ranking'
    else:
        code = 'both' if left - right and right - left else 'extra' if left - right else 'missing'
    return (
        code,
        'violated_requirement' if required is True else 'optional_difference' if required is False else 'review'
    )


def name(op):
    return json.dumps(list(op), separators=(',', ':'), ensure_ascii=False)


def op_check(required, observed, grant, ordered=()):
    """Two user turns form a barrier. Extra declared edges may narrow commutation."""

    def event(x):
        id = name(x)
        return Event(id, writes=((id, 'written'),))
    normal = sorted(required)
    barrier = [(a, b) for a in normal if a[0] == 'a' for b in normal if b[0] == 'b']
    edges = tuple(((name(a), name(b)) for a, b in [*barrier, *ordered]))
    policy = Contract(
        tuple(map(event, normal)),
        edges,
        permitted=frozenset(map(name, grant)),
        protected=frozenset([name(('protected', 'guard'))])
    )
    return check(policy, tuple(map(event, observed)))
