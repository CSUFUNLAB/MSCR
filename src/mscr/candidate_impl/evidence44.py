"""Evidence records are scoped to one public request or one versioned continuation.
The admission check reconstructs the evidence from the public inputs. It never reads test targets.
"""
import re
from .types39 import plain, typed, wire, errors, supported, evidence, same, mentions, userturns, digest
from .candidate43 import focus, visible, masked, quantity_slots, lexical_slots, LINK, CONTINUE, SHIFT, ASK, NEG, OR
from .polarity43 import revised
from ..host import resolve
from .guard39 import changes
from .guard42 import parent as original_parent, child as original_child, role_in
from .actions38 import apply_action
# Only interpret references in the actual new request. A menu is not an acceptance.
PRONOUN = r"\b(?:this one|that one|the one|its|it|their|that|this|they|them|its own)\b|这(?:家|个|里|间|一)|那(?:家|个|里|间|一)|它|他家|她家|此处|该(?:家|处|店)"
QUESTION = r"\b(?:what|which|tell|show|about|details?|does|can|where|how|when|more information)\b|吗|呢|多少|什么|怎样|怎么|哪里|哪儿|查询|查一下|帮.*查|告诉|了解|几点|有无|发给|问一下|[?？]"
ANOTHER = r"\b(?:another|someone else|something else|other (?:option|choice|one)|different|instead|alternatives?|elsewhere)\b|换一|另(?:一个|外)|其他|别的|再(?:来|找|推荐|帮|给)"
SELECT = r"\b(?:choose|pick|select|book|accept|prefer this|more about|go with|take this)\b|选择|就(?:定|要|去|选|它|这)|选它|去.{1,30}吧|(?:很|挺|真|感觉)不错"
REFERENCE_DENY = r"\b(?:exclude|avoid|except|anything but|don't want|do not want|rather than|not that|not this)\b|不要|不想|不是这|算了|排除|别选|除了|不喜欢"
RETRACTION = r"\b(?:remove|forget|drop|ignore|withdraw|no longer|any is fine|doesn't matter)\b|取消|去掉|不限制|无所谓|不用考虑|不限"
LOCATION = r"\b(?:near(?:by)?|around|located (?:in|at)|close to|in the area of|in)\s*$|(?:位于|靠近|在|附近)\s*$"
REQUEST = r"\b(?:find|look for|looking for|show me|suggest|want|need|require|must|should|only|recommend|prefer)\b|想找|想要|要求|需要|推荐|帮我找|给我找|安排|有没有|哪家|哪个|有无"
UNCERTAIN = r"\b(?:please keep|same|as before|previous|former|those|keep|still|remain|them|also|in addition|with the above)\b|保持|保留|原来|照旧|同样|不变|刚才|先前|仍然|还是原|和之前|其他条件|那些|它们"


def extract(c, text, aliases):
    """One typed assertion per unambiguous field. No draft values are used to fill missing evidence."""
    spans = visible(c, text, aliases)
    lex = lexical_slots(c, text, spans, {})
    q, _ = quantity_slots(c, masked(text, spans, c))
    values = {**lex, **q}
    facts = {}
    t = plain(text)
    for h, v in values.items():
        p = c[h]
        rep = typed(p, v)
        if rep is None:
            continue
        occ = [dict(start=a, end=b, literal=t[a:b], canonical=u) for a, b, k, u in spans if k == h]
        kind = 'quantity' if h in q else 'lexical'
        if kind == 'lexical' and any((s['literal'] != plain(s['canonical']) for s in occ)):
            if not all((s['literal'] == plain(s['canonical']) or any((plain(k) == s['literal'] and x == s['canonical'] for k, x in aliases.items())) for s in occ)):
                continue
            kind = 'alias'
        facts[h] = dict(value=v, op=rep[0], kind=kind, spans=occ)
    return facts


def frame(c, scope, topic, aliases, proposal):
    text, cut = focus(scope['active'], topic)
    facts = extract(c, text, aliases)
    source = digest([scope['active'], topic, scope['hints'], scope['origin']])
    return dict(source=source, cut=cut, window=digest(text), facts=facts, proposal=digest(proposal))


def propose(c, scope, draft, topic, aliases):
    proposed, info = revised(c, scope, draft, topic, aliases)
    # The value proposal and its bounded evidence travel together.
    record = frame(c, scope, topic, aliases, proposed)
    assert info['offset'] == record['cut']
    return (proposed, info, record)


def explicit(c, h, v, facts):
    return h in facts and same(c[h], facts[h]['value'], v)


def stale_or_duplicate(c, h, prior, proposed, facts, txt, cut):
    v = prior[h]
    if h in facts or role_in(h, c[h], txt):
        return None
    if cut and (not evidence(c[h], v, txt)) and (not re.search(UNCERTAIN, plain(txt))):
        if c[h]['kind'] == 'entity' and re.search(LINK, plain(txt)):
            return None
        if c[h].get('identity') and re.search(PRONOUN, plain(txt)):
            return None
        return 'prior_window'
    # A literal inside another field is not independently enough to keep an incompatible role.
    if not cut or c[h]['kind'] in ('numeric', 'range') or v in c[h]['values']:
        return None
    for q, new in proposed.items():
        if q == h or not explicit(c, q, new, facts):
            continue
        if plain(v) == plain(new) and plain(txt).count(plain(v)) == 1:
            return 'duplicate_role'
    return None


def parent(c, before, proposed, initial, event, valid, scope, topic, aliases, record, enabled):
    ok, why, proof = original_parent(c, before, proposed, initial, event, valid, scope, ops=True, moves=True)
    if not enabled:
        return (ok, why, proof)
    if record != frame(c, scope, topic, aliases, proposed):
        raise ValueError('parent evidence mismatch')
    if ok or why not in ('weak_new_value', 'drops_supported') or (not valid) or (not event['ok']) or (not event['ids']) or errors(c, proposed):
        return (ok, why, proof)
    txt, cut = focus(scope['active'], topic)
    facts = record['facts']
    all_old = supported(c, before, userturns(scope['active']))
    lost = all_old - proposed.keys()
    sunset = {h: stale_or_duplicate(c, h, before, proposed, facts, txt, cut) for h in sorted(lost)}
    if any((not k for k in sunset.values())):
        return (ok, why, proof)
    if lost and (not cut or re.search(UNCERTAIN, plain(txt)) or (not re.search(ASK, plain(txt)))):
        return (ok, why, proof)
    # A change in wording or the first literal use of a topic name is weak evidence of a reset.
    # A productive request with supported filters needs an overt transition.
    if lost and initial['ok'] and initial['ids'] and (not re.search(SHIFT, plain(txt))):
        return (ok, why, proof)
    grounded = {h for h, v in proposed.items() if explicit(c, h, v, facts)}
    linked = {h for h, opts in scope['hints'].items() if len(opts) == 1 and proposed.get(h) == opts[0] and re.search(LINK, plain(txt))}
    known = grounded | linked | supported(c, proposed, txt)
    if not grounded or proposed.keys() - known:
        return (ok, why, proof)
    # Re-open a veto only for obsolete terms or an explicit public alias.
    mapped = {h for h in grounded if facts[h]['kind'] == 'alias'}
    if not mapped and (not lost):
        return (ok, why, proof)
    if why == 'weak_new_value' and (not mapped):
        return (ok, why, proof)
    if any((not explicit(c, h, v, facts) for h, v in proposed.items() if h in facts)):
        return (ok, why, proof)
    for h in changes(c, proposed, before):
        if h not in grounded | linked:
            # An independently supported explicit minimum can co-occur with an alias.
            z = typed(c[h], proposed[h])
            if not z or z[0] != 'at_least' or h not in known or (not re.search(r'\b(?:at least|minimum)\b|至少', plain(txt))):
                return (ok, why, proof)
        if h in all_old and evidence(c[h], before[h], txt) and (h not in grounded):
            z = typed(c[h], proposed[h])
            old = typed(c[h], before[h])
            if not (z and old and (old[0] == 'equal_to') and (z[0] == 'at_least') and (z[1] == old[1])):
                return (ok, why, proof)
    if any((h not in proposed and h in all_old and (h not in sunset) for h in facts)):
        return (ok, why, proof)
    rule = 'window' if lost else 'alias'
    return (True, 'shared_' + rule, dict(prior=why, rule=rule, retired=sunset, aliases=sorted(mapped), window=record['window']))


def delta(c, text, aliases, log, parent):
    """Read only the new user request. Identify a named subject before assigning its substrings."""
    s = plain(text)
    item, via = resolve(log)
    body = s
    spoken = log['mentioned']
    places = {}
    for q in spoken:
        z = plain(q['label'])
        # A subject label can also be the value of an explicit, spatial filter.
        if re.search(LOCATION, body[:body.find(z)]):
            options = [(h, v) for h, p in c.items() if p.get('spatial') for v in p['values'] if plain(v) == z]
            if len(options) == 1 and body.count(z) == 1:
                h, v = options[0]
                i = body.index(z)
                places.setdefault(h, []).append(dict(value=v, op='equal_to', kind='spatial', spans=[dict(start=i, end=i + len(z), literal=z, canonical=v)]))
        else:
            body = body.replace(z, ' ')
    # Negated existence questions do not negate the subsequent value.
    body = re.sub(r'\b(?:is|are|was|were) there no (?:other|alternative|more)\b', ' ', body)
    facts = extract(c, body, aliases)
    for h, rows in places.items():
        if h not in facts and len(rows) == 1 and (not re.search(OR + '|' + REFERENCE_DENY, s)):
            facts[h] = rows[0]
    if re.search(RETRACTION, s) or re.search(r'\b(?:same as|like the last|keep the same)\b|同样的|保持不变', s):
        facts = {}
    if re.search(REFERENCE_DENY, s):
        facts = {h: f for h, f in facts.items() if f['op'] == 'not'}
    edit = {h: f['value'] for h, f in facts.items() if not same(c[h], f['value'], parent.get(h))}
    # Preserve non-overlapping existing list values if the user explicitly adds further items.
    for h in list(edit):
        if c[h]['kind'] == 'list' and h in parent and re.search(r'\b(?:also|plus|too|add|as well)\b|还要|再加|也要|同时|追加', s):
            edit[h] = ' '.join(dict.fromkeys((parent[h] + ' ' + edit[h]).split()))
    named = bool(item and via == 'explicit')
    anaphora = bool(re.search(PRONOUN, s) and re.search(QUESTION + '|' + SELECT, s))
    request = bool(re.search(REQUEST, s))
    # Attribute questions referring to a single object do not automatically narrow the search.
    if item and (not places) and (anaphora or named) and (not request) and (not re.search(ANOTHER, s)):
        edit = {h: v for h, v in edit.items() if c[h]['kind'] in ('range', 'numeric') or role_in(h, c[h], s)}
    if edit:
        kind = 'REPLACE' if any((h in parent for h in edit)) else 'ADD'
        return (kind, edit, facts, 'explicit_edit')
    if facts or re.search(RETRACTION + '|' + REFERENCE_DENY, s):
        return (None, {}, facts, 'defer')
    if item and (not places) and (anaphora or (named and re.search(SELECT + '|' + QUESTION, s))):
        if not re.search(ANOTHER, s) or (re.search(LINK, s) and re.search(QUESTION, s) and (named or anaphora)):
            return ('SELECT', {}, facts, 'live_reference')
    return (None, {}, facts, 'defer')


def transition(c, follow, parent, ev, log, aliases, action, changes_in, enabled):
    if log['receipt'] != ev['version'] or log['user'] != digest(follow):
        raise ValueError('stale consumer evidence')
    if digest({h: v for h, v in log.items() if h != 'binding'}) != log['binding']:
        raise ValueError('bad reference binding')
    text = userturns(follow)
    mode, patch, facts, rule = delta(c, text, aliases, log, parent)
    if not enabled:
        mode = None
        rule = 'disabled'
    # Never let a stale or ambiguous expression select a different item.
    if mode == 'SELECT' and action == 'EXCLUDE' and (not re.search(SELECT, plain(text))):
        mode = None
        rule = 'defer'
    if mode == 'SELECT' and (log['ambiguous_mentions'] or (not log['mentioned'] and log['ambiguous_offers'])):
        mode = None
        rule = 'defer'
    if mode in ('ADD', 'REPLACE'):
        # An unparsed independently grounded edit is a veto against an incomplete reconstruction.
        if action in ('ADD', 'REPLACE'):
            kept = {h for h in supported(c, changes_in, text) if not c[h].get('identity') and c[h]['kind'] != 'entity' and (not same(c[h], parent.get(h), changes_in[h])) and (h not in patch)}
            if kept:
                mode = None
                rule = 'defer'
    if mode is None:
        mode, patch = (action, changes_in)
    record = dict(
        used=rule,
        source=log['binding'],
        prior=ev['version'],
        parent=digest(parent),
        facts=facts,
        original=dict(action=action, patch=changes_in),
        chosen=dict(action=mode, patch=patch),
    )
    return (mode, patch, record)


def child(c, base, parent, before, candidate, after, patch, action, turn, old_parent, a, log, aliases, proof, enabled):
    ok, why, legacy = original_child(c, base, parent, before, candidate, after, patch, action, turn, old_parent, ops=True, moves=True)
    if not enabled:
        return (ok, why, legacy)
    raw = proof['original']
    act, edit, checked = transition(c, turn, parent, a, log, aliases, raw['action'], raw['patch'], True)
    if checked != proof or (act, edit) != (action, patch) or apply_action(act, edit, parent, log, c)[0] != candidate:
        raise ValueError('consumer evidence mismatch')
    if ok or proof['used'] != 'explicit_edit' or why not in ('lost_value', 'weak_edit', 'ungrounded_delta', 'ungrounded_value'):
        return (ok, why, legacy)
    if not after['ok'] or not after['ids'] or errors(c, candidate):
        return (ok, why, legacy)
    required = supported(c, base, userturns(turn))
    for h in required:
        if h not in edit and (not same(c[h], candidate.get(h), base[h])):
            return (ok, why, legacy)
    if not set(edit) <= proof['facts'].keys():
        return (ok, why, legacy)
    if any((not same(c[h], candidate.get(h), v) for h, v in edit.items())):
        return (ok, why, legacy)
    return (True, 'shared_delta', dict(prior=why, rule='delta', source=proof['source']))
