"""Canonical typed values, comparisons and user evidence. No task, endpoint, corpus or model keys."""
from ..host import digest
from .protocol import plain, mentions, userturns
from .mscr37 import parse, render
from functools import lru_cache
import re
WORD = {v: str(i) for i, v in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split())}


def decimal_text(v):
    v = plain(v)
    if v in WORD:
        return WORD[v]
    if re.fullmatch(r'\d{1,12}(?:\.\d+)?', v):
        v = v.rstrip('0').rstrip('.') if '.' in v else v
        head, sep, tail = v.partition('.')
        return str(int(head)) + sep + tail
    return None


def numbers(text):
    return re.sub(r'\b(' + '|'.join(WORD) + r')\b', lambda m: WORD[m[1]], plain(text))
ZERO = r'(?:\b(?:free of charge|no cost|free admission|complimentary|zero cost)\b|免费|免票|不收费|无费用)'
MIN = r'(?:>=|≥|\bat least\b|\bminimum(?: of)?\b|\bno less than\b|\bnot below\b|不少于|至少|不低于|最低(?:为)?)'
MAX = r'(?:<=|≤|\bat most\b|\bmaximum(?: of)?\b|\bno more than\b|至多|不高于|不超过)'


def range_value(p, v):
    s = plain(v).replace(' ', '')
    unit = p.get('unit', '')
    if unit:
        s = s.replace(unit, '')
    if p.get('supports_zero') and re.fullmatch(ZERO, s):
        return ('exact', ('0',))
    m = re.fullmatch(r'(\d+(?:\.\d+)?)[-–~至](\d+(?:\.\d+)?)', s)
    if m and p.get('mode') != 'floor':
        a, b = (decimal_text(m[1]), decimal_text(m[2]))
        if a is not None and b is not None and (float(a) <= float(b)):
            return ('band', (a, b))
    m = re.fullmatch(r'(>=|<=|≤|≥|不低于|不超过|至少|至多)?(\d+(?:\.\d+)?)(以上|以下|及以上|及以下)?', s)
    if not m:
        return None
    a = decimal_text(m[2])
    if a is None:
        return None
    top = m[1] in ('<=', '≤', '不超过', '至多') or m[3] in ('以下', '及以下')
    bot = m[1] in ('>=', '≥', '不低于', '至少') or m[3] in ('以上', '及以上')
    if top and bot:
        return None
    if p.get('mode') == 'floor':
        if top:
            return None
        return ('lower', (a,))
    return ('upper' if top else 'lower' if bot else 'exact', (a,))


def typed(p, value):
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    if re.search(r'''["']\s*[,}]\s*["']|["']\s*:\s*["']''', v):
        return None
    if p['kind'] == 'range':
        return range_value(p, v)
    if p['grammar'] == 'literal':
        return ('literal', (v,))
    name, parts = parse(v)
    if name not in p['ops'] or not parts or any((not b.strip() for b in parts)):
        return None
    if p['kind'] == 'numeric':
        parts = [decimal_text(b) for b in parts]
        if any((b is None for b in parts)):
            return None
    if p['kind'] in ('enum', 'numeric') and p['values']:
        vocabulary = {plain(s): s for s in p['values']}
        if any((plain(s) not in vocabulary for s in parts)):
            return None
        parts = [vocabulary[plain(s)] for s in parts]
    if name == 'one_of':
        parts = sorted(set(parts), key=plain)
        if len(parts) == 1:
            name = 'equal_to'
    return (name, tuple(parts))


def wire(p, rep):
    op, values = rep
    if p['kind'] == 'range':
        return '-'.join(values) + p.get('unit', '') + {'upper': '以下', 'lower': '以上'}.get(op, '')
    if op == 'literal':
        return values[0]
    return render(op, list(values))


def same(p, x, y):
    if x == y:
        return True
    a = typed(p, x)
    return a is not None and a == typed(p, y)


def normalize(c, args):
    return {h: wire(c[h], rep) if (rep := typed(c[h], v)) else v for h, v in args.items()}


def matches_all(vals, txt):
    return all((mentions(v, txt) for v in vals))


def numeric_support(n, txt):
    return bool(re.search(r'(?<![\d.])' + re.escape(n) + r'(?!\d|\.\d)', numbers(txt)))


def evidence(p, v, text):
    x = typed(p, v)
    if not x:
        return False
    op, vals = x
    txt = plain(text)
    if p['kind'] == 'range':
        if p.get('supports_zero') and '0' in vals and re.search(ZERO, txt):
            return op == 'exact' and vals == ('0',)
        if not all((numeric_support(v, txt) for v in vals)):
            return False
        if op == 'upper':
            return bool(re.search(MAX + r'|以下', txt))
        if op == 'lower' and p.get('mode') != 'floor':
            return bool(re.search(MIN + r'|以上', txt))
        return True
    if p['kind'] == 'numeric':
        return all((numeric_support(z, txt) for z in vals))
    if p['kind'] == 'list':
        return matches_all(vals[0].split(), txt)
    return matches_all(vals, txt)


def supported(c, values, text):
    # A shorter word nested in a different complete value cannot support two roles on its own.
    accepted = {h for h, v in values.items() if evidence(c[h], v, text)}
    keep = set(accepted)
    for h in sorted(accepted):
        p = c[h]
        if p['kind'] in ('range', 'numeric'):
            continue
        for part in typed(p, values[h])[1]:
            t = plain(text)
            for k in sorted(accepted - {h}):
                for longer in typed(c[k], values[k])[1]:
                    if plain(part) != plain(longer) and plain(part) in plain(longer):
                        t = t.replace(plain(longer), ' ')
            if mentions(part, text) and (not mentions(part, t)):
                keep.discard(h)
    return keep


def errors(c, values):
    return {h for h, v in values.items() if typed(c[h], v) is None}
