"""Additional sufficient evidence for edits rejected by the frozen guard.
No data provider, model, task labels or reference answers at this boundary.
"""
import re
from .guard39 import protect_parent, protect_child, changes
from .types39 import plain, typed, numbers, MIN, MAX, errors, same, evidence, supported, userturns, mentions
from .candidate39 import role
NUM = r'(?<![\d.])\d+(?:\.\d+)?(?!\d|\.\d)'
ALT = r'\b(?:or|either)\b|或者|或是|还是|或'
BOUND = MIN + r'|\bno less\b|\ba minimum\b|起码|及?以上'
NOT_MIN = MAX + r'|\b(?:exactly|exact|only|(?<!no )less than|under|(?<!not )below|at most|no more|not at least)\b|仅限|恰好|正好|以下|(?<!不)低于'


def names(h, p):
    return {plain(h).replace('_', ' '), *role(h, p)} - {''}


def role_in(h, p, t):
    return any((mentions(z, t) for z in names(h, p)))


def unit_in(p, n, t):
    unit = plain(p.get('unit', ''))
    return bool(unit and re.search(r'(?<![\d.])' + re.escape(n) + r'\s*' + re.escape(unit), t))


def has_number(n, t):
    return re.search(r'(?<![\d.])' + re.escape(n) + r'(?!\d|\.\d)', t) is not None


def statements(text):
    return [numbers(v) for v in re.split(r'[\n,;!?，。；！？]|\.(?!\d)', text) if v.strip()]


def lower_proof(c, h, n, txt):
    fields = [f for f in c if c[f]['kind'] in ('numeric', 'range')]
    for line in reversed(statements(txt)):
        if not has_number(n, line):
            continue
        if not re.search(BOUND, line) or re.search(NOT_MIN, line):
            return False
        if len(re.findall(NUM, line)) != 1 or re.search(ALT, line):
            return False
        # A number in an unrelated phrase must not convert an equality.
        candidates = [k for k in fields if role_in(k, c[k], line) or unit_in(c[k], n, line)]
        if candidates:
            return candidates == [h]
        if len(fields) == 1:
            # An isolated reply such as "at least 8" is unambiguous only with one numeric role.
            simple = re.sub(BOUND, ' ', line)
            simple = re.sub(NUM, ' ', simple)
            return not re.sub(r'\b(?:a|of|please|prefer|is|the|it|i|would|like|want|should|be)\b|[ \t.]+', '', simple)
        return False
    return False


def alt_proof(values, txt):
    if len(values) < 2 or re.search(r'\b(?:not|except|avoid|without|neither)\b|不要|排除', txt, re.I):
        return False
    # All alternatives must appear in one utterance with a disjunction.
    for line in txt.splitlines():
        if not all((mentions(v, line) for v in values)):
            continue
        text = plain(line)
        for v in sorted(values, key=len, reverse=True):
            text = text.replace(plain(v), ' @ ')
        return text.count('@') >= len(values) and bool(re.search(ALT, text[text.find('@'):text.rfind('@')]))
    return False


def expansion(c, h, x, y, text):
    a = typed(c[h], x)
    b = typed(c[h], y)
    if not a or not b:
        return False
    if a[0] == 'equal_to' and b[0] == 'at_least' and (a[1] == b[1]) and (c[h]['kind'] == 'numeric'):
        return lower_proof(c, h, a[1][0], text)
    if a[0] in ('equal_to', 'one_of') and b[0] == 'one_of' and (set(a[1]) < set(b[1])):
        return alt_proof(b[1], text)
    return False


def proved_widening(c, old, new, before, after, text):
    if not after['ok'] or not after['ids'] or (not before['ok']) or (old.keys() != new.keys()):
        return False
    if any((new[k] != old[k] for k in errors(c, new) | errors(c, old))):
        return False
    delta = changes(c, new, old)
    if not delta or not set(before['ids']) < set(after['ids']):
        return False
    return all((expansion(c, k, old[k], new[k], text) for k in delta))


def vocabulary(p, value):
    return bool(p['values']) and any((plain(t) == plain(value) for t in p['values']))


def covered(c, h, v, k, w, text):
    """Is the entire old evidence a duplicate or a mislabeled form of the new condition?"""
    if h == k or role_in(h, c[h], text) or (not evidence(c[k], w, text)):
        return False
    p, q = (c[h], c[k])
    src = typed(p, v)
    dst = typed(q, w)
    if not src or not dst or src[0] in ('not', 'one_of') or (dst[0] in ('not', 'one_of')):
        return False
    a, b = (src[1], dst[1])
    context = numbers(text)
    if q['kind'] in ('numeric', 'range'):
        if dst[0] in ('lower', 'at_least') and re.search(MAX + '|以下', context):
            return False
        if dst[0] in ('upper', 'less_than') and re.search(BOUND, context):
            return False
        if any((len(re.findall(r'(?<![\d.])' + re.escape(z) + r'(?!\d|\.\d)', context)) != 1 for z in b)):
            return False
        if not (role_in(k, q, context) or any((unit_in(q, z, context) for z in b))):
            return False
        if p['kind'] in ('numeric', 'range'):
            if any((unit_in(p, z, context) for z in a)):
                return False
            if a != b:
                return False
            # Explicit operators must be compatible.
            if src[0] in ('upper', 'lower', 'at_least', 'less_than') and src[0] != dst[0]:
                return False
        else:
            old = numbers(v)
            if tuple(re.findall(NUM, old)) != tuple(b):
                return False
            if re.search(MAX + '|以下', old) and dst[0] != 'upper':
                return False
            if re.search(BOUND, old) and dst[0] not in ('lower', 'at_least'):
                return False
            # Reject a number embedded in an independent product, name, or material.
            rest = re.sub(NUM, ' ', old)
            for token in sorted(names(k, q) | {plain(q.get('unit', ''))}, key=len, reverse=True):
                if token:
                    rest = rest.replace(token, ' ')
            rest = re.sub(BOUND + '|' + MAX + '|以下', ' ', rest)
            if re.search(r'\w', rest):
                return False
        return True
    if len(a) != 1 or len(b) != 1 or plain(a[0]) != plain(b[0]):
        return False
    if plain(text).count(plain(a[0])) != 1:
        return False
    return not vocabulary(p, a[0]) and (role_in(k, q, text) or vocabulary(q, b[0]))


def reassigned(c, prior, new, text, before, after):
    if not after['ok'] or not after['ids'] or (not new) or errors(c, new):
        return {}
    old = supported(c, prior, text)
    visible = supported(c, new, text)
    lost = old - new.keys()
    if not lost or changes(c, new, prior) - visible:
        return {}
    proof = {}
    for h in sorted(lost):
        dest = [k for k in sorted(visible) if covered(c, h, prior[h], k, new[k], text)]
        if len(dest) != 1:
            return {}
        proof[h] = dest[0]
    # Do not relax a restrictive, productive filter just because two strings overlap.
    if before['ids'] and (not all((c[q]['kind'] in ('numeric', 'range') and role_in(q, c[q], text) and (c[h]['kind'] not in ('numeric', 'range')) for h, q in proof.items()))):
        return {}
    return proof


def parent(c, before, proposed, initial, event, valid, scope, *, ops, moves):
    verdict, why = protect_parent(c, before, proposed, initial, event, valid, scope)
    detail = dict(prior=why, move={}, rule='legacy')
    if not valid or not event['ok'] or (not event['ids']) or (before == proposed):
        return (verdict, why, detail)
    txt = userturns(scope['active'])
    if ops:
        if verdict and proved_widening(c, proposed, before, event, initial, txt):
            return (False, 'retain_explicit_operator', dict(detail, rule='operator'))
        if not verdict and proved_widening(c, before, proposed, initial, event, txt):
            return (True, 'proved_operator', dict(detail, rule='operator'))
    if moves and (not verdict) and (why == 'drops_supported'):
        proof = reassigned(c, before, proposed, txt, initial, event)
        if proof:
            prior = {k: v for k, v in before.items() if k not in proof}
            # All other supported roles still have veto power.
            touched = {k for k in supported(c, prior, txt) if not same(c[k], prior[k], proposed.get(k))}
            if not touched:
                return (True, 'proved_reassignment', dict(detail, rule='role', move=proof))
    return (verdict, why, detail)


def child(c, base, parent, before, candidate, after, patch, action, turn, old_parent, *, ops, moves):
    verdict, why = protect_child(c, base, parent, before, candidate, after, patch, action, turn, old_parent)
    detail = dict(prior=why, move={}, rule='legacy')
    if action not in ('ADD', 'REPLACE') or not after['ok'] or (not after['ids']):
        return (verdict, why, detail)
    txt = userturns(turn)
    if ops:
        if verdict and proved_widening(c, candidate, base, after, before, txt):
            return (False, 'retain_explicit_operator', dict(detail, rule='operator'))
        if not verdict and proved_widening(c, base, candidate, before, after, txt):
            return (True, 'proved_operator', dict(detail, rule='operator'))
    if moves and (not verdict) and (why == 'lost_value'):
        proof = reassigned(c, base, candidate, txt, before, after)
        if proof and set(proof.values()) <= set(patch):
            prior = {k: v for k, v in base.items() if k not in proof}
            ok, _ = protect_child(c, prior, parent, before, candidate, after, patch, action, turn, old_parent)
            if ok:
                return (True, 'proved_reassignment', dict(detail, rule='role', move=proof))
    return (verdict, why, detail)
