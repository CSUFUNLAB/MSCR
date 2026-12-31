"""One deterministic draft pass before the first probe. Receives a schema and one visible window."""
import re
from .types39 import plain, userturns, mentions, typed, wire, evidence, numbers, MIN, MAX, ZERO, decimal_text
from .candidate39 import LINK, role
from .protocol import visible_choices
ASK = r'\b(?:find|search|recommend|looking for|show me|want|need|another)\b|推荐|找(?:个|一|下)|帮.{0,4}找|想找|打算|安排|哪个|哪家|介绍一|有没有'
SHIFT = r'\b(?:after that|next|now|another|different|instead)\b|接下来|之后|以后|换个|换一|另外|再给|再帮|还想|结束后|完.{0,3}后'
CONTINUE = r'\b(?:also|same|keep|these|those|add|in addition)\b|原来|刚才|上述|之前的|同样|还要|这些|其中|继续'
OR = r'\b(?:or|either)\b|或者|或是|还是|或'
NEG = r"\b(?:avoid|except|excluding|exclude|without|no|anything but|other than|neither|not|don['’]t|wouldn['’]t)\b|不要|不想|排除|别选|除了"
CUT = r'[，。？！；,;?!\n]|\.(?!\d)|\b(?:but|however|and)\b|但是|不过|并且|而且'
N = r'\d+(?:\.\d+)?'
ATLEAST = MIN + r'|\b(?:a minimum|no fewer than)\b'
BELOW = r'\b(?:less than|under|below|fewer than)\b|少于|低于'
ANY = r"\b(?:anywhere|any|either|whatever|no preference|do not care|don['’]t care|don['’]t mind|doesn['’]t matter|forget)\b|无所谓|不限|随便|不要求|都行"
FUNCTION_WORDS = {'没有', '其他', '这个', '什么', '提供', '要求', '可以', '有的', '时间', '推荐', '需要', '还有', '请问', 'other', 'any', 'none', 'and', 'null'}


def focus(window, topic):
    turns = userturns(window).splitlines()
    if not turns:
        return ('', 0)
    # Do not treat a later one-slot reply or a request to refine previous results as a reset.
    for k in range(len(turns) - 1, 0, -1):
        msg = plain(turns[k])
        if re.search(CONTINUE, msg) or not re.search(ASK, msg):
            continue
        if not topic or plain(topic) not in msg:
            continue
        before = plain(' '.join(turns[:k]))
        if re.search(SHIFT, msg) or plain(topic) not in before or (re.search(r'有没有|哪家|哪个', msg) and (not re.search(LINK, msg)) and (k >= 2)):
            return ('\n'.join(turns[k:]), k)
    return ('\n'.join(turns), 0)


def exclusions(prefix):
    clause = re.split(CUT, plain(prefix))[-1]
    if re.search(r"\b(?:do not mind|not only|no less|no more|don['’]t mind|no preference)\b|不仅|不但|不介意", clause):
        return False
    return bool(re.search(NEG, clause[-48:]))


def visible(c, txt, aliases):
    """Unambiguous public value spans. Do not use terms inside longer terms twice."""
    s = plain(txt)
    candidates = set()
    for h, p in c.items():
        if p['kind'] in ('numeric', 'range'):
            continue
        for v in visible_choices(p['values'], txt):
            candidates.add((h, v, plain(v)))
        if p['kind'] == 'enum':
            for src, dst in aliases.items():
                if plain(src) in s and dst in p['values'] and mentions(src, s):
                    candidates.add((h, dst, plain(src)))
    spans = []
    for h, v, word in sorted(candidates):
        expr = re.escape(word)
        if re.search(r'[a-z]', word) and (not re.search(r'[\u3400-\u9fff]', word)):
            expr = r'(?<!\w)' + expr + r'(?!\w)'
        for m in re.finditer(expr, s):
            spans.append((m.start(), m.end(), h, v))
    keep = []
    for a, b, h, v in sorted(spans):
        if any((i <= a and j >= b and ((i, j) != (a, b)) for i, j, _, _ in spans)):
            continue
        if any((i == a and j == b and (q != h or u != v) for i, j, q, u in spans)):
            continue
        if len(s[a:b]) < 2 or s[a:b] in FUNCTION_WORDS:
            continue
        keep.append((a, b, h, v))
    return keep


def masked(text, spans, c):
    # A digit or 'free' inside a product name or a listed amenity is not a separate range.
    s = plain(text)
    for a, b, h, v in reversed(spans):
        if c[h]['kind'] != 'numeric':
            s = s[:a] + ' ' * (b - a) + s[b:]
    return s


def quantity_slots(c, text):
    """Anchor by adjacent units or role names. No assignment by the magnitude of a number."""
    slots = {h: p for h, p in c.items() if p['kind'] in ('numeric', 'range')}
    found = {}
    owners = {}
    s = numbers(text)
    bands = []

    def add(h, op, vs):
        p = slots[h]
        v = wire(p, (op, vs))
        if typed(p, v) != (op, vs):
            return
        found.setdefault(h, set()).add(v)
        for n in vs:
            owners.setdefault(n, set()).add(h)
    for h, p in slots.items():
        unit = plain(p.get('unit', ''))
        if not unit:
            continue
        u = re.escape(unit)
        group = r'(?<![\d.])(' + N + r')\s*(?:' + u + r'\s*)?[-–~至到]\s*(' + N + r')\s*' + u
        if p.get('mode') != 'floor' and sum((q.get('unit') == p['unit'] for q in slots.values())) == 1:
            for m in re.finditer(group, s):
                v1, v2 = map(decimal_text, m.groups())
                bands.append(m.span())
                if v1 and v2 and (float(v1) <= float(v2)):
                    add(h, 'band', (v1, v2))
    for m in re.finditer(r'(?<![\d.])' + N + r'(?!\d|\.\d)', s):
        if any((a <= m.start() < b for a, b in bands)):
            continue
        val = decimal_text(m[0])
        if val is None:
            continue
        left = re.split(CUT, s[:m.start()])[-1][-52:]
        right = re.split(CUT, s[m.end():])[0][:32]
        if re.search(r'\d\s*(?:[\u3400-\u9fff]|[a-z])?\s*[-–~至到]\s*$', left) or re.match(r'\s*(?:[\u3400-\u9fff]|[a-z])?\s*[-–~至到]\s*\d', right):
            continue
        units = []
        roles = []
        for h, p in slots.items():
            u = plain(p.get('unit', ''))
            if u and re.match(r'\s*' + re.escape(u), right):
                units.append(h)
            names = '(?:' + '|'.join((re.escape(t) for t in role(h, p) if t)) + ')s?'
            if re.search(r'(?<![a-z])' + names + r'(?:\s*(?:should be|ought to be|is|of|must be|at|a|to be|has|为|是|在|要|' + ATLEAST + '|' + MAX + '|' + BELOW + r'))*\s*$', left) or re.match(r'[\s-]*(?:(?:as the|for the)\s+)?' + names + r'(?![a-z])', right):
                roles.append(h)
        targets = units or roles
        if len(targets) != 1:
            continue
        h = targets[0]
        p = slots[h]
        if units and roles and (h not in roles):
            continue
        if p['kind'] == 'numeric' and p['values'] and (val not in p['values']):
            continue
        suffix = re.sub(r'^\s*' + re.escape(plain(p.get('unit', ''))), '', right).lstrip()
        high = bool(re.match(r'及?以下', suffix) or re.search('(?:' + MAX + r')\s*$', left))
        low = bool(re.match(r'及?以上', suffix) or re.search('(?:' + ATLEAST + r')(?:\s+(?:a|of|the|[a-z]+s?)){0,3}\s*$', left))
        less = bool(re.search('(?:' + BELOW + r')\s*$', left))
        if high and low:
            continue
        if p['kind'] == 'range':
            if p.get('mode') == 'floor' and (high or (less and (not low))):
                continue
            if less and (not high) and (not low):
                continue
            op = 'lower' if low or p.get('mode') == 'floor' else 'upper' if high else 'exact'
        else:
            if high or re.match(r'\s*(?:or|或)\b', right) or re.search(r'(?:or|或)\s*$', left):
                continue
            op = 'at_least' if low else 'less_than' if less else 'equal_to'
            if op not in p['ops']:
                continue
        add(h, op, (val,))
    zeros = [h for h, p in slots.items() if p.get('supports_zero')]
    if len(zeros) == 1:
        for m in re.finditer(ZERO, s):
            if not exclusions(s[:m.start()]) and (not re.search(r'不$|非$', s[:m.start()])):
                add(zeros[0], 'exact', ('0',))
    return ({h: next(iter(v)) for h, v in found.items() if len(v) == 1}, owners)


def lexical_slots(c, txt, spans, draft):
    s = plain(txt)
    result = {}
    for h, p in c.items():
        if p.get('identity') or p['kind'] in ('range', 'numeric', 'entity'):
            continue
        spans_h = [(a, b, v) for a, b, name, v in spans if name == h]
        if not spans_h:
            continue
        opts = list(dict.fromkeys((v for a, b, v in spans_h)))
        negative = {v for a, b, v in spans_h if exclusions(s[:a])}
        if p['kind'] == 'enum':
            if len(opts) == 1:
                if negative and 'not' not in p['ops']:
                    continue
                result[h] = wire(p, ('not' if negative else 'equal_to', (opts[0],)))
            elif 'one_of' in p['ops'] and (not negative) and re.search(OR, s[spans_h[0][1]:spans_h[-1][0]]):
                result[h] = wire(p, ('one_of', tuple(sorted(opts, key=plain))))
        elif negative:
            continue
        elif p['kind'] == 'list' and (not re.search(OR, s[spans_h[0][1]:spans_h[-1][0]])):
            if any((' ' in v for v in opts)):
                continue
            # Retain user-provided substrings even when only some list elements are in the index.
            tail = [v for v in draft.get(h, '').split() if mentions(v, s) and (not any((plain(v) in plain(x) for x in opts)))]
            result[h] = ' '.join(dict.fromkeys(opts + tail))
        elif p['kind'] == 'text' and len(opts) == 1:
            result[h] = opts[0]
    return result


def indirect(p, v, txt, aliases):
    """Keep the draft when the model resolved a partial phrase or a variant of a public value."""
    t = plain(txt)
    rep = typed(p, v)
    if p.get('spatial') and re.search(LINK, t) and mentions(v, t):
        return True
    if not rep or rep[0] != 'equal_to':
        return False
    parts = re.findall(r'[a-z]{4,}', plain(rep[1][0]))
    if any((re.search(r'\b' + re.escape(z) + r'(?:s|ly|d|ed)?\b', t) for z in parts)):
        return True
    if any((mentions(x, t) and rep[1][0] == y for x, y in aliases.items())):
        return True
    return any((re.fullmatch(r'[a-z]{5,}', plain(x)) and re.search(r'\b(?:in|un|non-?)' + re.escape(plain(x)) + r'\b', t) for x in p['values']))


def improve(c, scope, draft, topic, aliases, *, filtering=True, rebuild=True):
    """Neither the checkpoint nor downstream evidence is available here."""
    if not filtering and (not rebuild):
        return (dict(draft), {})
    full = userturns(scope['active'])
    txt, offset = focus(scope['active'], topic) if filtering else (full, 0)
    spans = visible(c, txt, aliases)
    stripped = masked(txt, spans, c)
    quantities, owners = quantity_slots(c, stripped)
    lexical = lexical_slots(c, txt, spans, draft)
    expected = {**lexical, **quantities}
    hints = scope['hints'] if not offset or re.search(LINK, plain(txt)) else {}
    out = dict(draft)
    reason = {}
    if rebuild:
        for h, v in expected.items():
            p = c[h]
            if h in draft and p['kind'] in ('range', 'numeric'):
                prior = typed(p, draft[h])
                rep = typed(p, v)
                # "of 5" doesn't disprove a comparison. Do not replace it on weak evidence.
                if prior and rep[0] in ('equal_to', 'exact') and (prior[1] == rep[1]) and (prior[0] != rep[0]):
                    expected[h] = draft[h]
                    continue
            if v != draft.get(h):
                out[h] = v
                reason[h] = 'quantity' if h in quantities else 'vocabulary'
    if filtering:
        seen = set()
        for h, v in out.items():
            p = c[h]
            rep = typed(p, v)
            if v == expected.get(h) or v in hints.get(h, []):
                seen.add(h)
                continue
            if p['kind'] == 'enum' and indirect(p, v, txt, aliases):
                seen.add(h)
                continue
            if not rep:
                continue
            if p['kind'] in ('numeric', 'range'):
                if not evidence(p, v, stripped):
                    continue
                if any((n in owners and h not in owners[n] for n in rep[1])):
                    continue
                if '1' in rep[1] and (not re.search(r'(?<![\d.])1(?!\d|\.\d)', stripped)) and (h not in quantities):
                    if re.search(r'\bone\b', stripped) and (not re.search(ATLEAST, stripped)):
                        continue
            elif not evidence(p, v, txt):
                continue
            if p['kind'] == 'entity' and (not re.search(LINK, plain(txt))):
                continue
            if any((k != h and plain(v) in plain(value) and (plain(v) not in stripped) for a, b, k, value in spans)):
                continue
            seen.add(h)
        if seen:
            for h in sorted(set(out) - seen):
                p = c[h]
                v = out[h]
                if h in hints and hints[h] and (h not in expected):
                    continue
                # Leave valid unmentioned paraphrases linked to explicit roles for the language model.
                rep = typed(p, v)
                if p['kind'] == 'enum' and rep and (rep[0] == 'equal_to') and any((mentions(r, txt) for r in role(h, p))) and (not re.search(ANY, plain(txt))) and (h not in expected):
                    continue
                if p['kind'] == 'entity' and re.search(LINK, plain(txt)) and (v in p['values']):
                    continue
                reason[h] = 'older' if offset and evidence(p, v, full) else 'unanchored'
                del out[h]
    return (out, dict(offset=offset, changes={h: r for h, r in reason.items() if draft.get(h) != out.get(h)}))
