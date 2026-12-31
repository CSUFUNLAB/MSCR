"""Field-level dependency projection from a public transcript and a versioned parent.
No service, model, dataset, example, target state or scoring API is consulted here.
"""
from ..host import digest
from .types39 import plain, errors, same, evidence, supported, userturns
from . import history45 as h
from . import evidence48 as old
from .decision45 import equal_ids, covered
from ..host import resolve
import re


def role(p):
    if p.get('identity'):
        return 'object'
    if old.is_ref(p):
        return 'relation'
    return 'filter'


def graph(c, parent, event, request, text, prior, renew, reset, explicit=False):
    """Lifetimes for a single consumer. Authority is separate from historical provenance."""
    scope = digest([event['version'], parent])
    now = plain(text)
    live = old.corroborated(c, parent, now)
    seen = old.corroborated(c, parent, prior)
    nodes = {}
    retire = []
    for k, v in sorted(parent.items()):
        p = c[k]
        kind = role(p)
        direct = k in live
        if kind == 'relation' and (not h.yes(h.LOCATION_LINK + '|' + h.DEICTIC, now)) and (not p.get('spatial')):
            direct = False
        if p['kind'] == 'list' and any((h.mentions(x, now) for x in v.split())):
            direct = True
        grounded = k in seen or same(p, request.get(k), v)
        if k in renew:
            status = 'renew' if same(p, renew[k], v) else 'replace'
        elif direct:
            status = 'renew'
        elif not reset:
            status = 'carry'
        elif kind != 'filter':
            status = 'expire'
        elif explicit:
            status = 'expire'
        elif grounded:
            status = 'carry'
        else:
            status = 'expire'
        if status in ('expire', 'replace'):
            retire.append(k)
        nodes[k] = dict(
            kind=kind,
            authority='user' if grounded else 'unconfirmed',
            edge=scope if kind != 'filter' or not grounded else digest([k, v, prior]),
            status=status,
            explicit=direct,
        )
    return dict(
        parent=digest(parent),
        version=event['version'],
        text=digest(text),
        reset=bool(reset),
        fields=nodes,
        retire=retire,
        patch=digest(renew),
    )


def project(plan, parent, event, text, patch):
    if (plan['parent'], plan['version'], plan['text'], plan['patch']) != (digest(parent), event['version'], digest(text), digest(patch)):
        raise ValueError('stale or substituted dependency')
    if set(plan['fields']) != set(parent) or sorted(plan['retire']) != sorted((k for k, x in plan['fields'].items() if x['status'] in ('expire', 'replace'))):
        raise ValueError('invalid field dependencies')
    return {k: v for k, v in parent.items() if k not in plan['retire']}


def committed(catalog, op, q, previous, x):
    """A unique current selection requires affirmative public evidence."""
    if not h.present(x) or len(x['ids']) != 1:
        return False
    reg = catalog.registry
    identity = reg.display[op][0]
    if identity not in previous:
        return False
    text = h.users(q)[-1]
    s = plain(text)
    if h.yes(h.DECLINE + '|' + h.NEW, s):
        return False
    if not h.yes(h.APPROVE + '|' + h.DETAIL, s) or (h.yes(h.GOAL, s) and (not h.yes(h.APPROVE, s))):
        return False
    known, amb = reg.extract(op, text)
    if known and len(h.names_in(catalog, text)) > 1 and (not h.yes(h.APPROVE, s)):
        return False
    if known or amb:
        return not amb and list(known) == x['ids']
    if not h.yes(h.POINT, s):
        return False
    lines = q.splitlines()
    if len(lines) < 3 or not lines[-2].startswith('Assistant:'):
        return False
    known, amb = reg.extract(op, lines[-2])
    return not amb and list(known) == x['ids']


def admission(catalog, op, old_args, proposal, x, y, valid, ctx, q, accepted):
    c = catalog.metadata(op)
    f = ctx['frame']
    facts = f['values']
    txt = f.get('text', '')
    s = plain(txt)
    prior = '\n'.join(h.users('\n'.join(q.splitlines()[:max(f['active'], 0)])))
    reset = bool(facts and f['act'] == 'search' and (h.yes(h.GOAL + '|' + h.SEARCH, s) or h.target(catalog, op, s) == op))
    plan = graph(c, old_args, x, {}, txt, prior, facts, reset, h.yes(h.NEW, s))
    if equal_ids(x, y) or not valid or (not h.present(y)) or errors(c, proposal):
        return (accepted, None, plan)
    subject = committed(catalog, op, q, old_args, x)
    if subject and (not set(x['ids']) <= set(y['ids'])):
        return (False, 'chosen_subject', plan)
    if subject and f.get('trailing') and (len(y['ids']) > 1) and (not h.yes(h.NEW + '|' + h.DISCARD, plain(h.users(q)[-1]))):
        return (False, 'chosen_subject', plan)
    if accepted or not reset or (not facts) or (not proposal) or subject:
        return (accepted, None, plan)
    if h.yes(old.AMBIG + '|' + h.CANCEL + '|' + h.REFINE + '|' + old.PLURAL, s):
        return (False, None, plan)
    if h.yes(h.DECLINE, s) and (not h.yes(h.NEW, s)):
        return (False, None, plan)
    if any((c[k].get('identity') for k in proposal)):
        return (False, None, plan)
    if not old.match_frame(c, facts, proposal):
        return (False, None, plan)
    if h.yes(h.LOCATION_LINK, s) and (not any((old.is_ref(c[k]) for k in proposal))):
        return (False, None, plan)
    if f['trailing'] and (not h.present(x)) and (len(facts) < 2):
        return (False, None, plan)
    if f['trailing'] and h.present(x) and (not set(x['ids']) <= set(y['ids'])):
        return (False, None, plan)
    if not all((evidence(c[k], v, txt) or old.is_ref(c[k]) for k, v in proposal.items())):
        return (False, None, plan)
    removed = [k for k, v in old_args.items() if not same(c[k], v, proposal.get(k))]
    if not removed or not set(removed) <= set(plan['retire']):
        return (False, None, plan)
    if any((plan['fields'][k]['explicit'] for k in removed)):
        return (False, None, plan)
    if h.present(x) and any((c[k].get('identity') for k in removed)) and (not set(x['ids']) <= set(y['ids'])):
        return (False, None, plan)
    if any((c[k].get('spatial') for k in removed)) and h.yes(h.DEICTIC, s):
        return (False, None, plan)
    return (True, 'expired_evidence', plan)


def representation(c, prev, chosen, x, y, ctx, q, execute, cache):
    """Re-use previous representation if equivalent and supported, or drop unsupported
    result-derived attributes only after verifying the exact same set of objects."""
    if not h.present(y) or not chosen:
        return
    f = ctx['frame']
    facts = f['values']
    txt = f.get('text', '')
    if equal_ids(x, y) and prev != chosen and (not errors(c, prev)) and (set(chosen) == set(prev)) and covered(c, chosen, prev):
        return (prev, x, 'keep_equivalent')
    if not facts or errors(c, facts) or (not covered(c, facts, chosen)):
        return
    if h.yes(old.AMBIG, plain(txt)):
        return
    now = old.corroborated(c, chosen, userturns(q))
    essential = {k: v for k, v in chosen.items() if k in now or k in facts or c[k].get('identity') or (old.is_ref(c[k]) and h.yes(h.LOCATION_LINK, plain(txt)))}
    if not essential or essential == chosen or errors(c, essential):
        return
    if len(essential) == 1 and c[next(iter(essential))].get('identity'):
        return
    result = next((e for k, e in cache if essential == k), None)
    if result is None:
        result = execute('a', essential)
    if equal_ids(result, y):
        return (essential, result, 'same_set_prune')


def boundary(catalog, op, q, turn, aliases, log, ctx, parent, a):
    """Compute the identical future applicability test for any published parent."""
    if log['receipt'] != a['version'] or log['user'] != digest(turn) or digest({k: v for k, v in log.items() if k != 'binding'}) != log['binding']:
        raise ValueError('changed version or message')
    c = catalog.metadata(op)
    s = plain(userturns(turn))
    body = s
    names = h.names_in(catalog, s)
    for _, name in names:
        body = body.replace(plain(name), ' ')
    updates = h.basic(c, body, aliases)
    for k in list(updates):
        if not evidence(c[k], updates[k], body):
            updates.pop(k)
    relation = h.neighbor(catalog, op, s, q + '\nAssistant: ' + log['message'])
    f = ctx['frame']
    prior = plain(h.users(q)[-1])
    explicit = h.yes(h.NEW, s)
    detach = f['trailing'] and (h.yes(h.DETAIL, prior) or h.target(catalog, op, prior) not in (op, None))
    request = h.yes(h.GOAL, s) or h.target(catalog, op, s) == op
    independent = bool(explicit or (request and (detach or h.yes(h.DISCARD, s) or relation) and (not h.yes(h.REFINE + '|' + h.REFORM + '|' + old.PLURAL, s))))
    if names and (not relation):
        independent = False
    if h.yes(old.AMBIG + '|' + h.CANCEL, s) and (not explicit):
        independent = False
    if not updates and (not relation) and (not explicit):
        independent = False
    renew = {**updates, **relation}
    plan = graph(c, parent, a, f['values'], turn, userturns(q), renew, independent, explicit)
    plan.update(binding=log['binding'], renew=renew)
    return plan


def transition(catalog, op, turn, parent, a, log, plan, action, delta, change):
    """Materialize expirations before passing an incremental action to the consumer."""
    c = catalog.metadata(op)
    fields = plan['renew']
    s = plain(userturns(turn))
    if plan['binding'] != log['binding']:
        raise ValueError('binding mismatch')
    live = project(plan, parent, a, turn, fields)
    if action in ('SELECT', 'EXCLUDE', 'INVALID', 'REMOVE'):
        return (action, delta, change)

    def replace(new, reason):
        return ('FRESH', new, dict(change, used=reason, new=new, withdraw=sorted(parent)))
    if plan['reset'] and fields and (not errors(c, fields)):
        # The explicit full reset has already been materialized by the frozen transition.
        if action == 'FRESH':
            return (action, delta, change)
        if not any((k in fields and (not same(c[k], fields[k], v)) for k, v in delta.items())):
            if set(delta) <= set(fields) and plan['retire']:
                return replace({**live, **fields}, 'expired_dependencies')
    if action == 'FRESH' or plan['reset'] or h.yes(old.AMBIG + '|' + h.CANCEL + '|' + h.DECLINE, s):
        return (action, delta, change)
    if action not in ('KEEP', 'ADD', 'REPLACE') or not fields:
        return (action, delta, change)
    if any((c[k].get('identity') for k in parent)) or (h.yes(h.DETAIL, s) and h.yes(h.POINT, s)):
        return (action, delta, change)
    if h.yes(h.REFINE, s) or h.yes(h.REFORM, s) or (not h.yes(h.DETAIL, s) and len(s.split()) <= 5 and (len(s) <= 28)):
        patch = dict(delta)
        for k, v in fields.items():
            if k in parent and (not same(c[k], parent[k], v)) and (not h.yes(h.REFORM, s)):
                continue
            if k not in parent and k not in patch and (role(c[k]) == 'filter') and (c[k]['kind'] == 'enum') and (len(plain(v)) >= 2):
                patch[k] = v
        if patch != delta and (not errors(c, patch)):
            return ('ADD' if action == 'KEEP' else action, patch, dict(change, used='renewed_filter', new=patch))
    return (action, delta, change)


def consumer(c, turn, log, plan, action, parent, old_args, proposal, before, b, ok, reason, delta):
    s = plain(userturns(turn))
    identity = log['field']
    if not h.present(b) or errors(c, proposal):
        return (ok, reason)
    if action in ('SELECT', 'EXCLUDE', 'REMOVE'):
        return (ok, reason)
    if h.present(before) and (not equal_ids(before, b)):
        # Independent verification of an explicitly named old subject and list completeness.
        ids = [i['id'] for i in log['mentioned']]
        if identity in old_args and len(ids) == 1 and (before['ids'] == ids) and (not log['ambiguous_mentions']) and h.yes(h.DETAIL, s):
            if not plan['reset'] and (not h.yes(h.REFORM, s)):
                return (False, 'active_subject')
        for k, v in old_args.items():
            if c[k]['kind'] == 'list' and k in proposal and (set(proposal[k].split()) < set(v.split())):
                if evidence(c[k], v, s) and (not h.yes(old.AMBIG + '|' + h.CANCEL, s)):
                    return (False, 'complete_filter')
    if equal_ids(before, b) and (not errors(c, old_args)) and (set(proposal) == set(old_args)) and covered(c, old_args, proposal):
        return (False, 'same_ids')
    if not ok and (not equal_ids(before, b)) and (action in ('ADD', 'REPLACE')) and (not plan['reset']):
        if not delta or not set(delta) <= set(plan['renew']) or (not covered(c, delta, plan['renew'])):
            return (ok, reason)
        if not covered(c, delta, proposal) or covered(c, delta, old_args) or h.yes(old.AMBIG + '|' + h.CANCEL, s):
            return (ok, reason)
        if not set(old_args) - set(proposal) and all((proposal.get(k) == v for k, v in old_args.items() if k not in delta)):
            if all((k not in parent or same(c[k], parent[k], v) or h.yes(h.REFORM, s) for k, v in delta.items())):
                return (True, 'confirmed_update')
    return (ok, reason)
