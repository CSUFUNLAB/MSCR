"""Shared two-turn proposal adapter from the frozen comparison protocol.

The review controllers change an action prompt. Their own replies are decoded
through the same pre-guard projection used to generate the archived proposals.
"""
from ..candidate_impl import api, evidence44 as ev, history45 as history, decision45 as check, view57
from ..host import surface, digest
import copy

def recover(j, base, catalog, ask, query, aliases):
    past, policy, future = True, 'off', True
    public = surface(j)
    op = j['operation']
    c = catalog.metadata(op)
    topic = catalog.labels[op]
    q = j['question']
    turn = j['follow']
    prior = base['pair']
    x = base['trace']['a']['event']
    fr, _, _ = api.stage(dict(operation=op, question=q, follow=''), 'a', c)
    scope = api.literals(catalog, op, q)
    raw, valid = api.clean(fr['a'], ask('a', fr, api.request(fr, c, scope)))
    draft, filled = api.construct(c, scope, raw)
    initial, generation, _ = ev.propose(c, scope, draft, topic, aliases)
    fresh, context = history.current(catalog, op, q, aliases, initial)
    if not past:
        fresh = initial
        context = {**context, 'rule': 'original', 'value': digest(initial)}
    card = ev.frame(c, scope, topic, aliases, fresh)
    probes = {h: [] for h in 'ab'}

    def execute(h, args):
        e = query(op, args)
        probes[h].append(dict(args=args, version=e['version']))
        return e
    a = execute('a', fresh)
    if past and (fresh, context) != history.current(catalog, op, q, aliases, initial):
        raise ValueError('unstable history')
    if context['input'] != digest(q) or context['value'] != digest(fresh):
        raise ValueError('changed parent')
    take, why = check.first(c, prior['a'], fresh, x, a, valid, scope, topic, aliases, card, context, q, policy)
    parent = fresh if take else prior['a']
    if parent != fresh:
        a = execute('a', parent)
        if x != a:
            raise ValueError('changed snapshot')
    invalid = [] if (valid or not take) and a['ok'] else ['a']
    reg = catalog.registry
    log = reg.capture(j, a)
    if not reg.check(j, a, log):
        raise ValueError('invalid parent context')
    follow, _, opts = api.stage(public, 'b', c, a['view'])
    payload = ask('b', follow, api.transition_request(follow, follow['b'], parent, a, log, opts), parent, a['view'])
    act, patch = api.decode(follow['b'], payload)
    if act in ('ADD', 'REPLACE'):
        patch = api.normalize(c, patch)
    act, patch, legacy = ev.transition(c, turn, parent, a, log, aliases, act, patch, True)
    params = (catalog, op, q, turn, aliases, log, context['frame'], parent, a, act, patch, legacy)
    if future:
        action, delta, change = history.follow(*params)
        if (action, delta, change) != history.follow(*params):
            raise ValueError('unstable follow-up')
    else:
        action, delta = (act, patch)
        change = dict(used='original', source=log['binding'], parent=digest(parent), prior=a['version'], turn=digest(turn), frame=digest(context['frame']), new={}, withdraw=[])
    columns = c
    if action in ('SELECT', 'EXCLUDE') and log['field'] not in c:
        # The historical adapter exposes display-only identities without granting writes.
        columns = {**c, log['field']: {'ops': []}}
    proposal, via, item = check.materialize(action, delta, parent, log, columns)
    old = prior['b']
    before = base['trace']['b']['event']
    if proposal is None:
        final = old
        b = execute('b', old)
        reason = 'unresolved'
        invalid.append('b')
    else:
        final = proposal
        b = execute('b', proposal)
        if not check.valid_result(action, item, a, b):
            invalid.append('b')
            reason = 'effect_mismatch'
        else:
            ok, reason = check.second(c, old, parent, before, proposal, b, delta, action, turn, prior['a'], a, log, aliases, legacy, change, policy, context['frame'])
            if not ok and old != proposal:
                final = old
                b = execute('b', old)
                if b != before:
                    raise ValueError('changed consumer')
                if item is not None and reason == 'retain_new_condition':
                    item = None
                    via = 'preserved_filtered_result'
                if parent != prior['a'] and reason != 'same_ids':
                    invalid.append('b')
    if not b['ok'] and 'b' not in invalid:
        invalid.append('b')
    trace = {s: dict(event=e, requests=len(probes[s]), probes=probes[s], parent=a['version'] if s == 'b' else None) for s, e in [('a', a), ('b', b)]}
    return dict(pair=dict(a=parent, b=final), invalid=invalid, trace=trace, raw=dict(a=raw, b=payload), generation=generation, notes=dict(a=why, b=reason, via=via, action=action, changes=delta, referent=item, consumer=log['binding']), semantic=dict(a=card, b=legacy), review=dict(history=context, change=change, proposed_b=proposal, prior_a=initial))

def eligible(p):
    notes = p['notes']
    return p['invalid'] == ['b'] and notes.get('via') == 'unsupported' and (notes.get('b') == 'unresolved') and (notes.get('action') in ('SELECT', 'EXCLUDE')) and (not notes.get('referent'))

def apply_view(k, j, w, cat, reg, p, base):
    if not eligible(p):
        return
    op = j['operation']
    c = cat.metadata(op)
    log = p['binding']
    parent = p['pair']['a']
    a = p['trace']['a']['event']
    view = view57.project(c, j['follow'], log, parent, a, p['notes']['action'])
    if not view or not view57.compatible(view, j['follow'], log, base['pair'], parent, base['trace']['a']['event'], base['trace']['b']['event']):
        return
    n = copy.deepcopy(p)
    n.setdefault('intervention', {}).update(read_view=view, projected_action=view['action'])
    n['invalid'] = []
    n['pair']['b'] = dict(parent)
    b = w.query(op, dict(parent))
    assert b == a
    trail = n['trace']['b']
    trail['event'] = b
    trail['requests'] += 1
    trail['probes'].append(dict(args=dict(parent), version=b['version']))
    n['notes'].update(b='verified_read_view', action='VIEW', changes={}, via='read_only_view', consumer=log['binding'])
    if 'review' in n:
        n['review']['proposed_b'] = dict(parent)
        n['review']['change'].update(used='verified_read_view', new={}, withdraw=[])
    assert n['bills'] == p['bills'] and view57.verify(j, n, c, reg)
    return n
