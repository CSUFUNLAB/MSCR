import re
from .candidate43 import improve, visible, focus, plain, userturns, typed, wire, CUT
CONTRACTION = re.compile(r"\b(?:is|are|was|were|do|does|did|has|have|had|would|could|should|must|need|ca|wo)n['’]t\b", re.I)
NONEXCLUSION = re.compile(r"^\s*(?:mind\b|care\b|matter\b|only\b|necessarily\b|you\b|it\s+(?:a|the)\b)", re.I)


def revised(c, scope, draft, topic, aliases):
    result, info = improve(c, scope, draft, topic, aliases)
    text, offset = focus(scope['active'], topic)
    if not CONTRACTION.search(text):
        return (result, info)
    text = plain(text)
    use = visible(c, text, aliases)
    for h, p in c.items():
        if p['kind'] != 'enum' or p.get('identity') or 'not' not in p['ops']:
            continue
        hits = [(a, v) for a, b, q, v in use if q == h]
        if len(hits) != 1:
            continue
        i, v = hits[0]
        current = typed(p, result.get(h))
        if current not in (('equal_to', (v,)), ('not', (v,))):
            continue
        clause = re.split(CUT, text[:i])[-1]
        matches = list(CONTRACTION.finditer(clause))
        if len(matches) != 1:
            continue
        tail = clause[matches[0].end():]
        if NONEXCLUSION.search(tail):
            if current[0] == 'not' and typed(p, draft.get(h)) == ('equal_to', (v,)):
                result[h] = draft[h]
                info['changes'][h] = 'retain_draft'
            continue
        if current[0] != 'equal_to' or len(tail) > 42 or re.search(r'\b(?:not|but|except|although|unless|without)\b', tail):
            continue
        result[h] = wire(p, ('not', (v,)))
        info['changes'][h] = 'contracted_negative'
    return (result, info)
