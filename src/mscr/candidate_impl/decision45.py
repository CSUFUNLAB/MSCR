"""Bounded checks for accepting and retaining fields. Only the observed dialogue and receipts are available."""
from .history45 import DECLINE, DEICTIC, DETAIL, GOAL, NEW, ONLY, POINT, REFINE, errors, evidence, mentions, plain, present, resolve, same, sem, users, userturns, yes
from .operator44 import parent as guarded_operator
from .types39 import supported
from .actions38 import apply_action
from ..host import valid_result


def equal_ids(x, y):
    return x['ok'] and y['ok'] and (x['ids'] == y['ids'])


def covered(c, want, actual):
    return all((same(c[h], v, actual.get(h)) for h, v in want.items()))


def first(c, old, new, x, y, valid, scope, topic, aliases, proof, frame, q, protection):
    if protection == 'off':
        return (True, 'bypass')
    guard = sem.parent if protection == 'legacy' else guarded_operator
    ok, reason, _ = guard(c, old, new, x, y, valid, scope, topic, aliases, proof, True)
    if protection == 'legacy' or not valid or (not present(y)) or errors(c, new) or equal_ids(x, y):
        return (ok, reason)
    f = frame['frame']
    vals = f['values']
    rule = frame['rule']
    if present(x):
        # A prior location or named dependency still grounded in a local reference
        # is not retired just because it is outside the latest request window.
        s = plain(' '.join(users(q)[-2:]))
        initial_text = userturns(q)
        for h, v in old.items():
            if same(c[h], v, new.get(h)):
                continue
            p = c[h]
            if p.get('spatial') and h not in new and yes(DEICTIC, s) and evidence(p, v, initial_text):
                return (False, 'protect_location')
            if p['kind'] == 'entity' and h not in new and yes(REFINE, s) and mentions(v, q) and (not yes(NEW, s)):
                return (False, 'protect_dependency')
        # Don't replace a still-supported old filter with a bare mention.
        if vals and covered(c, vals, old) and (not covered(c, vals, new)) and (f['act'] != 'named'):
            if rule != 'local_reference' and (not yes(NEW, plain(users(q)[-1]))):
                return (False, 'keep_complete_request')
    if ok:
        return (True, reason)
    if rule == 'local_reference' and all((same(c[h], v, new.get(h)) for h, v in old.items())):
        added = set(new) - set(old)
        if added and all((c[h].get('spatial') and mentions(new[h], userturns(q)) for h in added)):
            return (True, 'proved_location')
    if rule not in ('prior_search', 'bound_relation', 'active_search') or not vals or vals != new:
        return (False, reason)
    # Both contradictory directions and unsolicited edits are excluded.
    txt = f.get('text', '')
    supported_now = supported(c, old, txt)
    if any((h not in new and (not c[h].get('identity')) and (c[h]['kind'] != 'entity') for h in supported_now)):
        return (False, reason)
    if present(x):
        if f['act'] == 'named' or (yes(REFINE, plain(txt)) and (not covered(c, old, new))):
            return (False, reason)
        for h, v in old.items():
            if same(c[h], v, new.get(h)):
                continue
            if c[h].get('identity') and h not in new and mentions(v, txt):
                return (False, reason)
            if h in supported_now and c[h]['kind'] in ('range', 'numeric') and (not same(c[h], new.get(h), v)):
                if evidence(c[h], v, txt) and (not evidence(c[h], new.get(h), txt)):
                    return (False, reason)
    return (True, 'verified_' + rule)


def materialize(act, edit, parent, log, c):
    if act != 'FRESH':
        return apply_action(act, edit, parent, log, c)
    if not edit or errors(c, edit):
        return (None, 'insufficient_new_request', None)
    return (dict(edit), 'fresh', None)


def second(c, old, a, x, candidate, y, edit, act, turn, previous, ae, log, aliases, legacy, record, protection, history):
    if protection == 'off':
        return (True, 'bypass')
    if record['used'] == 'original':
        ok, reason, _ = sem.child(c, old, a, x, candidate, y, edit, act, turn, previous, ae, log, aliases, legacy, True)
    else:
        ok, reason, _ = sem.original_child(c, old, a, x, candidate, y, edit, act, turn, previous, ops=True, moves=True)
    if protection == 'legacy':
        return (ok, reason)
    if not y['ok'] or not present(y) or errors(c, candidate) - errors(c, old):
        return (ok, reason)
    if equal_ids(x, y) and act != 'SELECT':
        return (False, 'same_ids')
    if act == 'FRESH':
        # A new independent request can retire old conditions but not a
        # separately grounded constraint on the very same turn.
        if record['new'] != candidate or not set(record['withdraw']) == set(a):
            raise ValueError('unproved reset')
        txt = userturns(turn)
        prior = supported(c, old, txt)
        if any((h not in candidate and (not c[h].get('identity')) and (c[h]['kind'] != 'entity') for h in prior)):
            return (False, 'retain_current')
        return (True, 'verified_' + record['used'])
    if act in ('SELECT', 'EXCLUDE', 'REMOVE'):
        return (ok, reason)
    if present(x) and act in ('ADD', 'REPLACE'):
        txt = plain(userturns(turn))
        cover = covered(c, edit, old)
        # The initial downstream state may already be an independent, complete
        # response. Do not paste a previous object onto it without a reference.
        if cover and set(old) == set(edit) and set(candidate) - set(old) and (not yes(REFINE, txt)):
            inherited = set(candidate) - set(old)
            if any((c[h].get('identity') for h in inherited)) and (not yes(POINT, txt)):
                return (False, 'protect_standalone')
            if history.get('trailing') and yes(GOAL, txt) and (not yes(POINT, txt)):
                return (False, 'protect_standalone')
        # When an explicit object and the existing downstream version agree,
        # an incidental attribute alone must not replace that object.
        person, via = resolve(log)
        if person and x['ids'] == [person['id']] and (log['field'] in old) and yes(POINT, txt) and yes(DETAIL, txt) and (not yes(DECLINE, txt)):
            if not yes(GOAL + '|' + ONLY, txt):
                return (False, 'protect_subject')
    return (ok, reason)
