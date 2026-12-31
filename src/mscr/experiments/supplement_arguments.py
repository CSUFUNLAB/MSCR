"""Selective argument reconciliation for a parameter-acknowledging endpoint.
Only the declared schema, visible turns, first draft and regenerated proposal are read.
The server's acknowledgement is never interpreted as evidence of business success.
"""
import re, datetime
from ..host import digest, surface
from ..candidate_impl.protocol import userturns, stage, clean
from ..candidate_impl.consumer58 import affirm, sealed
from ..candidate_impl import history45 as history
from ..comparison import _guide


def canonical(v):
    return str(v).strip().lower() if v is not None else ''


def norm(x):
    return {n: canonical(v) for n, v in x.items()}


def tokens(s):
    return re.findall('[^\\W_]+', str(s).casefold())


def words(s):
    return {w.rstrip('s') for w in tokens(s) if len(w) > 2 and w not in {'the', 'and', 'any', 'for', 'from', 'that', 'have', 'this', 'with', 'would', 'you', 'are', 'how', 'does', 'been', 'can', 'need', 'want', 'value', 'user', 'true', 'false', 'number', 'amount'}}


def terms(c, n):
    key = re.sub('([a-z])([A-Z])', '\\1 \\2', n)
    return words(key + ' ' + c[n].get('description', ''))


def literal(v, s):
    t = canonical(v)
    x = canonical(s)
    if not t or not x:
        return False
    if t.isascii():
        return re.search('(?<![a-z0-9])' + re.escape(t) + '(?![a-z0-9])', x) is not None
    return t in x
QUANTITIES = ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen', 'twenty')
RESET = '\\b(?:start over|new request|forget (?:it|that)|ignore (?:the )?previous|completely different|never mind|new search|cancel (?:the|that)|scratch that)\\b|重新开始|取消之前|不用了|换个需求|从头开始'
RELAX = '\\b(?:do not care|don.t care|any(?:thing)?|forget|withdraw|drop|ignore|remove|no preference|no longer|doesn.t matter|regardless|either|instead of|except|without)\\b|不要|去掉|随便|都行|不限|取消'
NEG = '\\b(?:not|no|never|don.t|isn.t|exclude|anything but)\\b|不要|不是|并非|不想'


def said(v, text):
    if literal(v, text):
        return True
    if v.isdigit() and len(v) <= 2 and (int(v) < len(QUANTITIES)):
        return literal(QUANTITIES[int(v)], text) or (int(v) <= 10 and '零一二三四五六七八九十'[int(v)] in text)
    return False


def mention(c, n, v, text):
    if said(v, text):
        return True
    if canonical(v) in ('true', 'false'):
        return bool(terms(c, n) & words(text))
    return False


def isolated(c, n, v, text):
    """Avoid binding the same small number to several roles."""
    if not said(v, text):
        return False
    if len(v) < 3 or v.isdigit():
        return bool(terms(c, n) & words(text))
    return canonical(v) not in ('true', 'false')


def interrogative_only(c, n, text):
    a = terms(c, n)
    related = [s.strip() for s in re.split('[\\n.!]', text) if a & words(s)]
    # A request for more matches can have the grammatical form of a question.
    if any((re.search('\\b(?:is|are) there\\b|\\b(?:another|any other|looking for|find me|show me|search for|do you have|can i get)\\b', s, re.I) for s in related)):
        return False
    return bool(related) and all((re.search('^(?:does|do|is|are|what|how|can you tell|tell me|which)\\b', s, re.I) and '?' in s for s in related))


def count_owners(c, q, text):
    """One quantified span cannot establish arbitrary extra units."""
    values = {}
    for n, v in q.items():
        if not v.isdigit() or not c[n].get('values') or len(v) > 2:
            continue
        values.setdefault(int(v), []).append(n)
    removed = {}
    for num, roles in values.items():
        if len(roles) < 2:
            continue
        aliases = {str(num)}
        if num < len(QUANTITIES):
            aliases.add(QUANTITIES[num])
        terms0 = tokens(text)
        loc = [i for i, u in enumerate(terms0) if u in aliases]
        if len(loc) != 1:
            continue
        i = loc[0]
        adjacent = words(' '.join(terms0[i + 1:i + 3]))
        winner = [n for n in roles if terms(c, n) & adjacent]
        if len(winner) == 1:
            for n in roles:
                if n != winner[0] and (not terms(c, n) & words(text)):
                    removed[n] = 'different_quantity_role'
    return removed


def clean_fields(c, raw, orig, text, dialogue, keep):
    q = dict(raw)
    reasons = {}
    disputed = count_owners(c, raw, text)
    for n, v in list(raw.items()):
        if n in keep and canonical(keep[n]) == canonical(v):
            continue
        if n in disputed:
            q.pop(n)
            reasons[n] = disputed[n]
            continue
        if said(v, text):
            continue
        opts = c[n].get('values', [])
        confirmed = affirm(text) and said(v, dialogue)
        if confirmed:
            continue
        if v.isdecimal() and len(v) <= 2 and opts and all((str(i).isdigit() for i in opts)) and (not literal(v, dialogue)):
            # A receipt does not entail an implicit quantity. A role cue can still
            # express it indirectly, so require absence of both kinds of evidence.
            if not terms(c, n) & words(text) and (not re.search('\\b(?:solo|pair|alone|double|single|only me|just me|myself)\\b', text, re.I)):
                q.pop(n)
                reasons[n] = 'unsupported_quantity'
        elif canonical(v) in ('true', 'false') and interrogative_only(c, n, text) and (not affirm(text)):
            q.pop(n)
            reasons[n] = 'attribute_question'
        elif not opts and 0 < len(v) <= 2 and v.isalpha() and (not literal(v, dialogue)) and any((canonical(v) in canonical(u) for k, u in raw.items() if n != k)):
            q.pop(n)
            reasons[n] = 'substring_only'
    return (q, reasons)


def reconcile(c, prior, raw, prefix, turn='', offer='', parent=None, expired=None):
    follow = parent is not None
    visible = turn if follow else prefix
    text = userturns(visible)
    users = history.users(visible)
    latest = users[-1] if users else text
    dialogue = offer + '\n' + turn if follow else prefix
    before = prior['b' if follow else 'a']
    keep = parent or {}
    q, why = clean_fields(c, raw, before, text, dialogue, keep)
    normal = not re.search(RESET + '|' + RELAX, latest, re.I)
    if normal:
        for n, v in before.items():
            if n in why or not isolated(c, n, v, latest) or re.search(NEG, latest, re.I):
                continue
            if n in q and (said(q[n], latest) or canonical(q[n]) == canonical(v)):
                continue
            if any((k != n and canonical(u) == canonical(v) for k, u in q.items())):
                continue
            if n in keep and canonical(v) == canonical(keep[n]) and (n in q):
                continue
            if c[n].get('values') and canonical(v) not in {canonical(x) for x in c[n]['values']}:
                continue
            q[n] = v
            why[n] = 'current_literal'
    if follow and normal:
        for n, v in parent.items():
            if n in q:
                continue
            # Recover unchanged requirements from the actual repaired parent.
            if canonical(before.get(n)) == canonical(v) or (n not in before and isolated(c, n, v, userturns(prefix))):
                q[n] = v
                why[n] = 'carried_parent'
    if follow:
        for n, v in (expired or {}).items():
            if n not in q or canonical(q[n]) != canonical(v):
                continue
            if mention(c, n, v, text) or (affirm(text) and mention(c, n, v, offer)):
                continue
            if re.search('\\b(?:same|again|previous|original)\\b|照旧|原来', text, re.I):
                continue
            if n in parent and mention(c, n, parent[n], text):
                continue
            # An edit removed from the previous proposal may reappear only with
            # fresh support or a role change.
            if n in parent:
                q[n] = parent[n]
            else:
                q.pop(n)
            why[n] = 'expired'
    for n, v in list(q.items()):
        if n in before and canonical(before[n]) == canonical(v):
            q[n] = before[n]
    return (q, why)


def removed(prior, raw, a):
    return {k: v for k, v in {**prior, **raw}.items() if k not in a}


def calendar_risks(c, pair, j):
    """A tool receipt does not supply a calendar. A four-digit year must have a source."""
    risks = {}
    for s, terms0 in pair.items():
        visible = j['question'] if s == 'a' else j['question'] + '\n' + j['announcement'] + '\n' + j['follow']
        for n, v in terms0.items():
            if c[n].get('values') or not re.fullmatch('\\d{4}-\\d{2}-\\d{2}', v):
                continue
            try:
                date = datetime.date.fromisoformat(v)
            except ValueError:
                risks.setdefault(s, {})[n] = 'invalid_date'
                continue
            if not re.search('(?<!\\d)' + str(date.year) + '(?!\\d)', visible):
                risks.setdefault(s, {})[n] = 'unanchored_year'
    return risks


def proof_of(j, prior, raw, pair, changes, events):
    return sealed(dict(source=digest(surface(j)), prior=digest(prior), raw=digest(raw), chosen=digest(pair), expiry=removed(prior['a'], raw['a'], pair['a']), parent=events['a']['version'], result=events['b']['version'], changes=changes))


def recover(j, base, contract, ask, execute, which):
    assert which in ('generate', 'follow', 'both')
    visible = surface(j)
    prior = base['pair']
    pair = {}
    raw = {}
    trace = {}
    changes = {}
    invalid = []
    a = None
    obs = None
    for side in 'ab':
        f, _, _ = stage(visible, side, contract, obs)
        # Same complete-state generator, sampler and grammar as the Full control.
        # No other method's decisions or grading results are available here.
        req = _guide(f, side, 'Full', None, a, obs)
        z = ask(side, f, req)
        val, valid = clean(f[side], z)
        raw[side] = val
        if not valid:
            invalid.append(side)
        if not valid or which == 'generate' or (which == 'follow' and side == 'a'):
            arg, why = (val, {})
        elif side == 'a':
            arg, why = reconcile(contract, prior, val, j['question'])
        else:
            arg, why = reconcile(contract, prior, val, j['question'], j['follow'], j['announcement'], a, removed(prior['a'], raw['a'], a))
        if any((n not in contract or not isinstance(v, str) for n, v in arg.items())):
            raise ValueError('undeclared field')
        event = execute(j['operation'], arg)
        if not event['ok'] and side not in invalid:
            invalid.append(side)
        trace[side] = dict(event=event, parent=None if side == 'a' else trace['a']['event']['version'], requests=1, probes=[dict(args=arg, version=event['version'])])
        pair[side] = arg
        changes[side] = why
        if side == 'a':
            a = arg
            obs = event['view']
    proof = proof_of(j, prior, raw, pair, changes, {s: t['event'] for s, t in trace.items()})
    risks = calendar_risks(contract, pair, j) if which == 'both' else {}
    if risks:
        invalid.append('calendar')
    return dict(pair=pair, trace=trace, raw=raw, invalid=invalid, notes=dict(a='argument_state', b='dependent_arguments', action='FRESH', referent=None, via='argument_state'), intervention=dict(argument_proof=proof, calendar=risks), generation=which)


def validate(j, base, c, p, which):
    a = p['pair']['a']
    r = p['raw']
    prior = base['pair']
    trace = p['trace']
    proof = p['intervention']['argument_proof']
    if trace['b']['parent'] != trace['a']['event']['version']:
        return False
    risk = calendar_risks(c, p['pair'], j) if which == 'both' else {}
    if risk != p['intervention']['calendar'] or bool(risk) != ('calendar' in p['invalid']):
        return False
    chosen = {}
    changes = {}
    for s in 'ab':
        if s in p['invalid'] or which == 'generate' or (which == 'follow' and s == 'a'):
            arg, why = (r[s], {})
        elif s == 'a':
            arg, why = reconcile(c, prior, r[s], j['question'])
        else:
            arg, why = reconcile(c, prior, r[s], j['question'], j['follow'], j['announcement'], a, removed(prior['a'], r['a'], a))
        chosen[s] = arg
        changes[s] = why
    return chosen == p['pair'] and proof == proof_of(j, prior, r, chosen, changes, {s: t['event'] for s, t in trace.items()})
