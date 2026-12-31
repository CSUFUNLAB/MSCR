"""Reconstruct the active user request separately from prior completed actions."""
from .types39 import MIN, ZERO, numbers, wire, normalize, typed, same, evidence, plain, userturns, mentions, digest
import copy, re
from .protocol import enc
from .protocol import stage, visible_choices
from .protocol import clean
from . import protocol as old
from .mscr37 import terms
import itertools
CLOSED = r'\b(?:confirmed|booked|completed|processed|submitted|successfully|done|is ready|reference (?:number|code|id)|confirmation code)\b|已(?:完成|成功|确认|预订|处理)|操作成功'
NEW = r'\b(?:now|also|another|instead|find|look for|looking for|recommend|want|need|visit|would like|search)\b|现在|另外|接下来|换一|还想|想找|帮我找|推荐'
LINK = r'\b(?:near(?:by)?|close to|same area|around|there|same location)\b|附近|旁边|周边|那里'
NEG = r'\b(?:not|no|exclude|except|avoid|without|other than|anything but)\b|不要|排除|不想|除了|别选'


def active_window(question, topics, current):
    lines = question.splitlines()
    mark = 0
    active = None
    closed = False
    for i, row in enumerate(lines):
        if row.startswith('Assistant:'):
            if re.search(CLOSED, plain(row)):
                closed = True
            continue
        if not row.startswith('User:'):
            continue
        msg = plain(row[5:])
        hits = sorted(((msg.index(plain(word)), tag) for tag, word in topics.items() if plain(word) in msg))
        if closed:
            mark = i
            closed = False
            active = None
        if not hits:
            continue
        if any((x == current for _, x in hits)) and re.search(NEW, msg):
            if active is not None and active != current:
                mark = i
            active = current
        elif active is None:
            active = hits[0][1]
    return ('\n'.join(lines[:mark]), '\n'.join(lines[mark:]))


def cross_fields(catalog, op, earlier, scope):
    if not earlier or not re.search(LINK, plain(userturns(scope))):
        return ({}, None)
    for line in reversed(earlier.splitlines()):
        resolved = []
        for service, entities in catalog.shared.items():
            ids, ambiguity = catalog.registry.extract(service, line)
            if ambiguity:
                return ({}, None)
            for uid in ids:
                if uid in entities:
                    resolved.append((service, uid))
        if not resolved:
            continue
        if len(resolved) != 1:
            return ({}, None)
        svc, uid = resolved[0]
        info = {}
        fields = catalog.metadata(op)
        for key, values in catalog.shared[svc][uid].items():
            if key not in fields or not fields[key].get('spatial'):
                continue
            vs = values if isinstance(values, list) else [values]
            allowed = [x for x in vs if x in fields[key]['values']]
            if allowed:
                info[key] = allowed[:6]
        if info:
            return (info, dict(tool=svc, id=uid, from_text=digest(line)))
    return ({}, None)


def role(h, p):
    words = [plain(h).replace('_', ' '), plain(p['description'])]
    return sorted(set((q.removesuffix('s') for q in words if len(q) <= 32)), key=lambda x: (-len(x), x))


def bound(h, p, text):
    """Explicit typed number plus adjacent field name, with no implicit comparison choice."""
    if p['kind'] != 'numeric':
        return None
    s = numbers(text)
    fields = '(?:' + '|'.join((re.escape(z) for z in role(h, p))) + ')s?'
    found = []
    num = r'(?P<x>\d+(?:\.\d+)?)'
    for expr in (r'(?P<op>' + MIN + r')?\s*' + num + r'\s*[- ]?\s*' + fields, fields + r'(?:\s+(?:of|is|should be|must be|at|with|to be))?\s*(?P<op>' + MIN + r')?\s*' + num):
        for match in re.finditer(expr, s):
            val = match['x']
            lower = match['op']
            if not lower:
                continue
            if val in p['values'] and 'at_least' in p['ops']:
                found.append('at_least(' + val + ')')
    return found[-1] if len(set(found)) == 1 else None


def literals(catalog, op, question):
    c = catalog.metadata(op)
    oldtxt, window = active_window(question, catalog.labels, op)
    active = userturns(window)
    links, origin = cross_fields(catalog, op, oldtxt, window)
    hits = {h: visible_choices(p['values'], active) for h, p in c.items() if p['values']}
    # Prefer maximal mentions across columns, e.g. do not infer a second role from a word inside a phrase.
    for h, p in c.items():
        if p['kind'] != 'enum' or h not in hits:
            continue
        remaining = []
        for v in hits[h]:
            stripped = plain(active)
            for k, other in hits.items():
                if h == k:
                    continue
                for u in other:
                    if plain(v) != plain(u) and plain(v) in plain(u):
                        stripped = stripped.replace(plain(u), ' ')
            if mentions(v, stripped):
                remaining.append(v)
        hits[h] = remaining
    fill = {}
    for h, p in c.items():
        values = hits.get(h, [])
        numeric = bound(h, p, active)
        if numeric:
            fill[h] = numeric
        elif p.get('supports_zero') and re.search(ZERO, plain(active)) and (not re.search(NEG, plain(active))):
            if sum((t.get('supports_zero', False) for t in c.values())) == 1:
                fill[h] = wire(p, ('exact', ('0',)))
        elif p['kind'] == 'enum' and (not p['identity']) and (len(values) == 1):
            v = values[0]
            where = plain(active).rfind(plain(v))
            prefix = plain(active)[max(0, where - 22):where]
            if len(plain(v)) >= 3 and (not re.search(NEG, prefix)) and (not re.search(r'\b(?:or|either)\b|或者', prefix)):
                if sum((v in options for options in hits.values())) == 1:
                    fill[h] = v
    return dict(active=window, reset=bool(oldtxt), hints=links, origin=origin, literals=fill, hits={h: v for h, v in hits.items() if v})
SYS = 'Recover the active filters for this call from the user turns. Focus on the latest task. An earlier completed task can supply a referenced object, never its unrelated constraints. Use the declared field roles. Minimums are lower bounds. Include every current requirement, keep exclusions, distinguish alternatives from exclusions. Leave unrequested fields null. A suggestion or an attribute question does not by itself add a filter. Return exactly the ordered JSON object.'


def request(frame, c, scope):
    fn = copy.deepcopy(frame['a'])
    options = {}
    for h, p in c.items():
        natural = scope['hits'].get(h, [])
        supplemental = scope['hints'].get(h, [])
        wanted = list(dict.fromkeys(natural + supplemental))
        opts = p['values'] if p['values'] and len(p['values']) <= 12 else wanted
        if opts:
            options[h] = opts
        menu = terms(p, wanted, opts, None)
        if menu:
            fn['parameters']['properties'][h]['enum'] = menu
    body = [fn['name'] + ' ' + fn['description'], old.rebuild(frame['a'])[0]]
    if options:
        body.append('Public options, not requirements ' + enc(options))
    if scope['hints']:
        body.append('Values linked to a previously mentioned object ' + enc(scope['hints']))
    body.extend(['Conversation for this request', scope['active'], 'Check required values and their operators.'])
    return (SYS, '\n'.join(body), old.rebuild(fn)[1], 256)


def construct(c, details, proposal):
    active = userturns(details['active'])
    chosen = normalize(c, proposal)
    fills = {}
    for h, v in details['literals'].items():
        if h in chosen and same(c[h], chosen[h], v):
            continue
        rep = typed(c[h], v)
        earlier = typed(c[h], chosen.get(h))
        if earlier and earlier[0] in ('one_of', 'not'):
            continue
        if not earlier or rep[0] == 'at_least' or c[h].get('supports_zero') or (not evidence(c[h], chosen[h], active)):
            chosen[h] = v
            fills[h] = v
    for h, values in details['hints'].items():
        if len(values) == 1 and h not in chosen:
            chosen[h] = values[0]
            fills[h] = values[0]
    return (chosen, fills)
