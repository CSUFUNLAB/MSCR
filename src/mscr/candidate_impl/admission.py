"""Proposal side of preflight for a previously denied, read-only follow-up."""
import re, copy
from . import ground62 as g, intent63 as it, resume60 as r
from ..host import digest


def literal(text):
    return g.norm(text)


def unambiguous(c, field, value, text):
    if not value or not r.closed(c[field]) or (not r.mentions(value, text)):
        return False
    owners = [k for k, s in c.items() if r.closed(s) and any((r.same(s, v, value) for v in s['values']))]
    return owners == [field] or (field in owners and it.field_in(field, text) and (not any((it.field_in(k, text) for k in owners if k != field))))


def derive(j, base, p, cat):
    """Build a separately checkable read. An old successful tool invocation is not proof by itself."""
    op = j['operation']
    c = cat.metadata(op)
    reg = cat.registry
    labels = reg.display[op][1]
    if p['invalid'] != ['b'] or base['invalid'] or (not p['visible']) or (not base['visible']):
        return
    if not r.current(c, j, base, p, reg):
        return
    old = base['pair']
    a = p['pair']['a']
    b = p['pair']['b']
    tr = p['trace']
    ea = tr['a']['event']
    eb = tr['b']['event']
    nt = p['notes']
    log = p['binding']
    proof = p['intervention']
    cp = proof['consumer_plan']
    if proof.get('expiry') or proof.get('read_view') or proof.get('refused_read'):
        return
    if cp['reset'] or cp['retire'] or any((v['status'] == 'expire' for v in cp['fields'].values())):
        return
    if nt['referent'] is not None or nt['action'] in ('EXCLUDE', 'INVALID', 'REMOVE') or nt['via'] in ('conflict', 'multiple', 'ambiguous_message'):
        return
    if log['ambiguous_mentions'] or log['ambiguous_offers'] or any((not v['present'] for v in log['mentioned'])):
        return
    if b != old['b'] or eb != base['trace']['b']['event'] or (not a) or (not b):
        return
    if not ea['ids'] or not ea['ok'] or (not eb['ok']) or (not eb['ids']):
        return
    if any((set(row) - set(c) or r.errors(c, row) for row in (a, b))):
        return
    text = r.plain(r.userturns(j['follow']))
    msg = j['announcement']
    if not text or g.hit('|'.join([r.MUTATE, it.REFERENCE, it.INVOKE, it.NEW_TOPIC, g.OTHER, g.SWITCH, g.ORD, g.BAD_MSG]), text):
        return
    if g.hit(g.BAD_MSG, msg) or (g.hit(r.MUTATE, msg) and (not g.hit(r.READ, text))):
        return
    if g.hit(g.ACK_ONLY, text) or g.hit(g.CHOOSE, text):
        return
    # No new scope is authorized here. Re-issue a previously materialized read only if we
    # can independently derive the same query and verify the current parent relationship.

    def plan(kind, witness, fields, uid=None):
        return dict(
            kind=kind,
            args=dict(b),
            parent=dict(a),
            evidence=witness,
            fields=fields,
            object=uid,
            operation=op,
            parent_version=ea['version'],
            consumer_version=eb['version'],
        )
    field = log['field']
    question = r.plain(r.userturns(j['question']))
    mentioned = g.names(labels, text)
    # Only bind a single object named in the current request, or explicitly offered
    # in the preceding message with membership in both the old and live results.
    uid, source = g.binding(labels, j, log, ea, base['trace']['a']['event'])
    if uid is not None:
        if source in ('user', 'offer') and uid in ea['ids'] and (eb['ids'] == [uid]) and (field in b) and (literal(b[field]) == literal(labels[uid])) and (not nt['changes']) and g.hit(r.READ, text) and (not g.hit(g.LIST + '|' + g.NEG + '|' + g.DENY + '|' + r.BROAD, text)) and (not g.hit(r'\b(?:more|further|additional|else|compare|alternative|both)\b|更多|再找|比较|ほか|もっと', text)) and (not re.search(r'\d', text.replace(r.plain(labels[uid]), ''))) and all((k == field or a.get(k) == v for k, v in b.items())) and all((k == field or b.get(k) == v for k, v in a.items())):
            return plan('named_read', source, [field], uid)
        return
    if source in ('stale', 'conflict', 'ambiguous'):
        return
    if mentioned or log['mentioned'] or nt['via'] == 'stale':
        return
    if field in a or field in b or (not set(eb['ids']) <= set(ea['ids'])):
        return
    if g.hit(g.NEG + '|' + g.OTHER + '|' + g.DENY + '|' + g.REL, text):
        return
    if any((k not in b for k in a)):
        return
    patch = {k: v for k, v in b.items() if a.get(k) != v}
    # no replacements, only refinements
    if any((k in a for k in patch)):
        return
    facts = r.terms(c, text, cp, a, old)
    if facts is None:
        return
    if any((not r.same(c[k], b.get(k), v) for k, v in facts.items())):
        return
    if patch:
        if set(facts) != set(patch) or not all((unambiguous(c, k, v, text) for k, v in patch.items())):
            return
        if any((not r.same(c[k], patch.get(k), v) for k, v in nt['changes'].items())):
            return
        rest = text
        for v in facts.values():
            rest = rest.replace(r.plain(v), ' ')
        if re.search(r'\d', rest):
            return
        if any((not r.mentions(v, question) and cp['fields'].get(k, {}).get('authority') != 'user' for k, v in a.items() if old['a'].get(k) != v)):
            return
        return plan('constraint_read', 'explicit_child_refinement', sorted(patch))
    if ea != eb or nt['changes'] or (not isinstance(p['raw']['b'], dict)):
        return
    if any((v not in ('', None) for v in (p['raw']['b'].get('edits') or {}).values())):
        return
    if len(facts) == 1:
        k, v = next(iter(facts.items()))
        if literal(text) == literal(v) and unambiguous(c, k, v, text) and (it.asked(c, msg) == k):
            return plan('confirm_read', 'confirmed_filter', [k])
    if not facts and it.open_only(text):
        k = it.asked(c, msg)
        if k and k not in a and (k != field) and (not g.hit(r.MUTATE, msg)) and (not log['offered']):
            return plan('open_read', 'unconstrained_reply', [k])
    if not facts and g.hit(it.REPEAT, text) and (not g.hit(it.MIXED + '|' + r.SINGLE, text)) and (not re.search(r'\d', text)):
        return plan('repeat_read', 'explicit_repeat', [])
    return None


def materialize(j, base, p, plan, query):
    """Mint a new read receipt only after independent, live verification. The denied action is retained."""
    op = j['operation']
    first = query(op, p['pair']['a'])
    second = query(op, plan['args'])
    if first != p['trace']['a']['event'] or second != p['trace']['b']['event']:
        return
    if not first['ok'] or not second['ok'] or (not second['ids']):
        return
    if not set(second['ids']) <= set(first['ids']):
        return
    if plan['object'] is not None and second['ids'] != [plan['object']]:
        return
    if plan['kind'] in ('confirm_read', 'open_read', 'repeat_read') and first != second:
        return
    n = copy.deepcopy(p)
    for s, evt in [('a', first), ('b', second)]:
        tr = n['trace'][s]
        tr['requests'] += 1
        tr['probes'].append(dict(args=dict(n['pair'][s]), version=evt['version']))
        tr.update(event=evt, parent=None if s == 'a' else first['version'])
    witness = dict(
        replaced=digest(p),
        denied=list(p['invalid']),
        previous=p['notes'],
        transcript=digest(j),
        plan=plan,
        base=digest(base),
        binding=p['binding']['binding'],
        observed=digest([first, second]),
    )
    n['intervention']['consumer_witness'] = dict(witness, seal=digest(witness))
    n['notes'].update(
        action='FRESH',
        b='verified_live_read',
        via=plan['kind'],
        changes={k: v for k, v in plan['args'].items() if plan['parent'].get(k) != v},
        referent=None,
    )
    n['review']['proposed_b'] = dict(plan['args'])
    n['review']['change'].update(used='verified_live_read', new=n['notes']['changes'], withdraw=[])
    n['invalid'] = []
    return n
