"""Operator parsing and rendering."""
import re
from itertools import combinations
from ..host import plain


def parse(v):
    if not v:
        return ('absent', [])
    m = re.fullmatch(r'(?i)(?:api\.)?(equal_to|not|one_of|at_least|less_than)\((.+)\)', v.strip())
    kind = m[1].lower() if m else 'equal_to'
    u = m[2] if m else v
    return (kind, [i.strip() for i in u.split(',')] if kind == 'one_of' else [u.strip()])


def render(op, values):
    if len(values) == 1 and op in ('equal_to', 'one_of'):
        return values[0]
    return op + '(' + ' , '.join(values) + ')'


def terms(attr, matched, options, parent):
    # Only close a grammar when there is an explicit finite domain or a grounded list.
    # Leave substring, range and multi-token roles open.
    if attr['kind'] not in ('enum', 'numeric'):
        return []
    allowed = options if len(attr['values']) <= 12 else matched
    if not allowed:
        return []
    values = list(allowed)
    if parent:
        op, bits = parse(parent)
        for b in bits:
            if b in attr['values'] and b not in values:
                values.append(b)
    menu = list(values)
    for op in attr['ops']:
        if op in ('equal_to', 'one_of'):
            continue
        menu.extend((render(op, [v]) for v in values))
    if 'one_of' in attr['ops']:
        for a, b in combinations(matched[:5], 2):
            menu.append(render('one_of', [a, b]))
    return list(dict.fromkeys(menu))


def canonical(p, v):
    if not v:
        return v
    if p['grammar'] != 'predicate':
        return v
    op, vs = parse(v)
    mapped = []
    for b in vs:
        if b in p['values']:
            mapped.append(b)
            continue
        matches = [x for x in p['values'] if plain(x) == plain(b)]
        mapped.append(matches[0] if len(matches) == 1 else b)
    return render(op, list(dict.fromkeys(mapped)))
