"""Source-aware request state. Decisions have no access to targets, corpora or task/model IDs."""
import re, unicodedata
from functools import lru_cache
from ..host import digest
from .types39 import plain, errors, same, evidence, userturns
from .decision45 import covered, equal_ids
from ..host import resolve
from . import history45 as h
from . import lifetime49 as previous
# These are speech acts. Catalogues, slot keys, option values and their semantics come from the caller.
UNSET = r'^(?:any(?:thing)?|whatever|no preference|no restriction|do not care|don.?t care|dontcare|unspecified|n/?a|不限|任意|都可以|无所谓|随便|不限制)$'
FAIL = r'\b(?:no (?:match|result|available|suitable|other)|cannot find|could not find|not available|nothing fits|none found|instead|unfortunately|unable to)\b|没(?:有|找到|查到|能)|不符|没有合适|抱歉|无法'
NEG = r'\b(?:without|exclude|avoid|except|not interested in|instead of|but not)\b|排除|不要|不想|除了|除外|不需要'
PICK = r'\b(?:choose|take (?:it|that)|select|settled on|that one|go with)\b|选(?:择|了|这|它|他)|就(?:这|它|他|去|要)|定下'
REPLY = r'[?？]|\b(?:which|what|prefer|would you like)\b|是否|什么|想要|需要'


def kind(p):
    return previous.role(p)


@lru_cache(maxsize=60000)
def form(v):
    return ''.join((ch for ch in plain(v) if ch.isalnum()))


@lru_cache(maxsize=8192)
def vocabulary(options):
    ans = {}
    for v in options:
        f = form(v)
        if f in ans and ans[f] != v:
            ans[f] = None
        else:
            ans[f] = v
    return ans


def closed(p):
    return p.get('grammar') == 'literal' and p['kind'] == 'enum' and bool(p.get('values')) and (kind(p) == 'filter')


def canonical(p, v):
    if not isinstance(v, str):
        return None
    if not closed(p):
        return v
    return vocabulary(tuple(p['values'])).get(form(v))


def wildcard(p, v):
    return closed(p) and canonical(p, v) is None and isinstance(v, str) and (re.fullmatch(UNSET, plain(v)) is not None)


def explicit(p, v, text):
    if not isinstance(v, str) or not v.strip():
        return False
    if evidence(p, v, text):
        return True
    if not closed(p):
        return False
    u = form(v)
    if len(u) > 2 and u in form(text) and any((ord(s) > 127 for s in text)) and (not u.isdecimal()):
        return True
    # An integer can be written with a Unicode numeral. A single decimal digit in an unrelated number is not evidence.
    if u.isdecimal() and len(u) == 1:
        return any((ord(ch) > 127 and unicodedata.numeric(ch, None) == int(u) for ch in text))
    return False


def cue(k, p, v, s):
    """Require independent lexical evidence even for two agreeing model calls.
    Avoid ambiguous fragments shared among multiple options."""
    name = form(k)
    term = form(v)
    text = form(s)
    if not text or not term:
        return False
    if explicit(p, v, s):
        return True
    # An adjacent transposition or punctuation variation in a full word.
    if len(term) >= 5:
        for token in re.findall(r'[^\W_]+', plain(s)):
            if len(token) == len(term) and sorted(term) == sorted(token) and (sum((a != b for a, b in zip(term, token))) == 2):
                return True
    vocab = [form(a) for a in p.get('values', ()) if form(a) != term]
    for i in range(len(term) - 1):
        fragment = term[i:i + 2]
        if fragment in text and (not fragment.isdecimal()) and (not any((fragment in a for a in vocab))):
            return True
    # A usable cue for a categorical field can also come from a user-supplied
    # attribute phrase. Details asked about a result are not constraints.
    if h.yes(h.DETAIL, plain(s)) and (not h.yes(h.GOAL, plain(s))):
        return False
    if len(name) >= 2 and name in text:
        return True
    if len(name) >= 4 and any((name[i:i + 3] in text for i in range(len(name) - 2))):
        return True
    if len(term) <= 2:
        shared = {a for a in term if ord(a) > 127 and a in text and (not any((a in alt for alt in vocab)))}
        if shared and any((x in text for x in name)):
            return True
    return False


def edited(p, v, other):
    return not same(p, v, other) and (not (closed(p) and canonical(p, v) and (canonical(p, v) == canonical(p, other))))


def usable(c, values):
    return not errors(c, values) and all((not closed(c[k]) or canonical(c[k], v) for k, v in values.items()))


def version(state):
    return digest({k: v for k, v in state.items() if k != 'proof'})


def snapshot(catalog, op, q, ctx, initial, raw, fresh):
    """Compile a ledger from a prefix. Assistant-only observations do not enter the request."""
    c = catalog.metadata(op)
    lines = q.splitlines()
    f = ctx['frame']
    user = [(i, s[5:].strip()) for i, s in enumerate(lines) if s.startswith('User:')]
    last, text = user[-1]
    body = plain(text)
    reset = max((i for i, s in user if h.yes(h.NEW, plain(s))), default=0)
    user = [(i, s) for i, s in user if i >= reset]
    messages = [(i, s[10:].strip()) for i, s in enumerate(lines) if i >= reset and s.startswith('Assistant:')]
    # A fallback recommendation can describe a different object from the last search.
    alternative = bool(f.get('trailing') and any((i > f['active'] and h.yes(FAIL, plain(s)) for i, s in messages)))
    records = {}
    goals = {}
    identified = []
    relations = {}
    observed = {}
    for k in sorted(set(initial) | set(raw) | set(fresh) | set(f['values'])):
        p = c[k]
        r = kind(p)
        events = []
        for v in sorted({z[k] for z in [initial, raw, fresh, f['values']] if k in z}):
            cv = canonical(p, v)
            if cv is None:
                continue
            hits = [i for i, s in user if explicit(p, cv, s) and (not h.yes(NEG, plain(s)))]
            stated = [i for i, s in messages if explicit(p, cv, s)]
            support = [name for name, source in [('checkpoint', initial), ('model', raw), ('proposal', fresh)] if k in source and (not edited(p, cv, source[k]))]
            events.append(dict(value=cv, user=hits, observed=stated, backing=support))
            if stated and (not hits):
                observed.setdefault(k, []).append(cv)
            if r == 'object' and hits:
                identified.append(dict(field=k, value=cv, turn=hits[-1]))
            if r == 'relation' and hits:
                relations[k] = cv
        records[k] = dict(role=r, events=events)
        if r != 'filter' or not closed(p):
            continue
        active = [e for e in events if e['user']]
        if active:
            latest = max((e['user'][-1] for e in active))
            values = {e['value'] for e in active if e['user'][-1] == latest}
            if len(values) == 1:
                goals[k] = dict(value=next(iter(values)), turn=latest, basis='utterance')
        # Agreement of two independently generated calls is useful for preservation.
        # It is never treated as an explicit user statement.
        if k not in goals and k in initial and (k in raw):
            prev = canonical(p, initial[k])
            if prev and prev == canonical(p, raw[k]):
                endorsed = any((cue(k, p, prev, txt) and (not h.yes(NEG, plain(txt))) for _, txt in user))
                if endorsed:
                    goals[k] = dict(value=prev, turn=None, basis='corroborated')
    snapshot = dict(
        input=digest(q),
        scope=digest([initial, raw, fresh]),
        constraints=goals,
        referents=identified,
        relations=relations,
        observations=observed,
        fields=records,
        last=last,
        reset=reset,
        alternative=alternative,
        renewed=bool(h.yes(h.NEW, body) or (h.yes(h.DISCARD, body) and h.yes(h.GOAL, body) and (not h.yes(h.REFINE, body)))),
        answering=bool(messages and messages[-1][0] == last - 1 and h.yes(REPLY, plain(messages[-1][1]))),
    )
    snapshot['proof'] = version(snapshot)
    return snapshot


def authorize(catalog, op, q, frame, state, prev, draft, x, y, accepted, reason):
    if state['proof'] != version(state) or state['input'] != digest(q):
        raise ValueError('invalid request evidence')
    c = catalog.metadata(op)
    if not h.present(y) or not draft or (not usable(c, draft)):
        return (accepted, reason)
    abandoned = {k for k, v in prev.items() if k not in draft or edited(c[k], v, draft[k])}
    if not abandoned:
        return (accepted, reason)
    if not h.present(x) and all((wildcard(c[k], prev[k]) or (closed(c[k]) and canonical(c[k], prev[k]) is None) for k in abandoned)):
        if covered(c, {k: v for k, v in prev.items() if k not in abandoned}, draft):
            return (True, 'invalid_old_filter')
    # A name that only occurred in a fallback recommendation must not veto the active search.
    facts = frame['frame']['values']
    if reason == 'chosen_subject' and state['alternative'] and facts and covered(c, facts, draft):
        if not any((k in draft and c[k].get('identity') for k in draft)):
            if not any((v['field'] in abandoned and v['turn'] == state['last'] for v in state['referents'])):
                return (True, 'separate_fallback')
    if accepted or h.present(x) or (not facts) or (not covered(c, facts, draft)):
        return (accepted, reason)
    if h.yes(NEG, plain(h.users(q)[-1])):
        return (accepted, reason)
    if not set(draft) <= set(facts) or any((c[k].get('identity') for k in draft)):
        return (accepted, reason)
    if any((k in state['constraints'] and state['constraints'][k]['basis'] == 'utterance' for k in abandoned)):
        return (accepted, reason)
    if any((e['user'] and (not edited(c[k], e['value'], prev[k])) for k in abandoned for e in state['fields'][k]['events'])):
        return (accepted, reason)
    if all((explicit(c[k], v, userturns(q)) for k, v in draft.items())):
        return (True, 'grounded_nonempty')
    return (accepted, reason)


def reconstruct(c, q, state, initial, raw, chosen, current, x, probe):
    """One bounded re-execution of a possible repair. No equal-set deletion."""
    if version(state) != state['proof'] or digest(q) != state['input']:
        raise ValueError('substituted prefix')
    now = plain(h.users(q)[-1])
    negated = h.yes(NEG, now)
    fresh = dict(chosen)
    claims = state['constraints']
    last = state['last']
    current_keys = {k for k, v in claims.items() if v['turn'] == last}
    consensus = {k for k, v in claims.items() if k in initial and k in raw and (not edited(c[k], initial[k], v['value'])) and (not edited(c[k], raw[k], v['value']))}
    reset = state['renewed'] and bool(current_keys) and (not state['answering'])
    for k, v in list(fresh.items()):
        if wildcard(c[k], v):
            fresh.pop(k)
        elif closed(c[k]) and canonical(c[k], v):
            fresh[k] = canonical(c[k], v)
    if not negated:
        if reset and len(current_keys) >= 2:
            for k, v in list(fresh.items()):
                if closed(c[k]) and k not in current_keys and (k not in consensus) and (not explicit(c[k], v, now)):
                    fresh.pop(k)
        for k, claim in claims.items():
            p = c[k]
            v = claim['value']
            current_claim = k in current_keys
            if k in fresh and (not edited(p, v, fresh[k])):
                continue
            if k in fresh and explicit(p, fresh[k], now):
                continue
            if reset and (not current_claim) and (claim['turn'] is not None):
                continue
            if h.yes(h.CANCEL, now) and (not current_claim):
                continue
            if claim['basis'] == 'corroborated':
                if k in fresh or (reset and state['reset']):
                    continue
                if not h.present(x) and (not current_keys) and (not state['answering']):
                    continue
            elif not current_claim:
                if k not in consensus and (not (state['answering'] and k in initial)):
                    continue
            elif k not in consensus and k not in raw and (k not in initial):
                continue
            if k in fresh and (not current_claim):
                continue
            fresh[k] = v
    if not fresh or not usable(c, fresh):
        return
    # A value from an assistant description can move to the observation side
    # of the handoff only if there is separate provenance AND equivalent execution.
    if fresh == chosen:
        if not h.present(current) or not state['referents']:
            return
        inferred = [k for k, v in chosen.items() if kind(c[k]) == 'filter' and k not in claims and (v in state['observations'].get(k, [])) and (not explicit(c[k], v, userturns(q))) and (not any((cue(k, c[k], v, s) for s in h.users(q))))]
        if not inferred:
            return
        reduced = {k: v for k, v in chosen.items() if k not in inferred}
        if not reduced or not any((c[k].get('identity') for k in reduced)):
            return
        checked = probe('a', reduced)
        if equal_ids(current, checked):
            return (reduced, checked, 'description_only')
        return
    # Never silently drop a non-wildcard operation on the strength of a zero-result draft.
    if fresh == initial:
        result = x
    else:
        result = probe('a', fresh)
    if not h.present(result):
        return
    if h.present(current) and (not equal_ids(current, result)):
        if not set(fresh) & (consensus | current_keys):
            return
        if any((c[k].get('identity') for k in chosen)) and (not set(current['ids']) & set(result['ids'])):
            return
    return (fresh, result, 'restore_evidence')


def bind(c, parent, a, log, ledger):
    """Persist references as read-only handles, separate from the reusable request."""
    if log['receipt'] != a['version'] or version(ledger) != ledger['proof']:
        raise ValueError('changed state')
    if digest({k: v for k, v in log.items() if k != 'binding'}) != log['binding']:
        raise ValueError('changed binding')
    record = dict(
        request={k: v for k, v in parent.items() if kind(c[k]) == 'filter'},
        objects={k: v for k, v in parent.items() if kind(c[k]) == 'object'},
        links={k: v for k, v in parent.items() if kind(c[k]) == 'relation'},
        observed=ledger['observations'],
        offers=[v['id'] for v in log['offered'] if v['present']],
        receipt=a['version'],
        binding=log['binding'],
        ledger=ledger['proof'],
        args=digest(parent),
    )
    record['proof'] = version(record)
    return record


def consume(c, action, delta, change, turn, log, parent, a, state, plan, raw, prior):
    if state['proof'] != version(state) or state['receipt'] != a['version'] or state['args'] != digest(parent) or (log['binding'] != state['binding']) or (log['user'] != digest(turn)):
        raise ValueError('stale consumer')
    if {**state['request'], **state['links'], **state['objects']} != parent or plan['binding'] != log['binding']:
        raise ValueError('state mismatch')
    s = plain(userturns(turn))
    intent = raw.get('action') if isinstance(raw, dict) else None
    edit = raw.get('edits') if isinstance(raw, dict) and isinstance(raw.get('edits'), dict) else {}
    if action in ('REMOVE', 'EXCLUDE', 'INVALID') or h.yes(NEG, s):
        return (action, delta, change)

    def fresh(q, tag):
        return ('FRESH', q, dict(change, used=tag, new=q, withdraw=sorted(parent)))
    field = log['field']
    who, via = resolve(log)
    # A former selected object may be the endpoint of a new relation.
    # Never reuse the object as the new target just because its name recurs.
    moved = {k: v for k, v in plan['renew'].items() if kind(c[k]) == 'relation' and any((form(v) == form(old) for old in state['objects'].values()))}
    if moved and plan['reset'] and h.yes(h.LOCATION_LINK, s) and h.yes(h.GOAL, s) and (action != 'SELECT'):
        updated = {k: v for k, v in delta.items() if kind(c[k]) != 'object'}
        updated.update(plan['renew'])
        if updated and usable(c, updated) and (action != 'FRESH' or updated != delta):
            return fresh(updated, 'reference_role_changed')
    if field in c and (not plan['reset']) and (not h.yes(h.DECLINE + '|' + h.DISCARD, s)):
        if action in ('KEEP', 'CLARIFY') and who and h.yes(h.DETAIL, s) and (not h.yes(h.GOAL + '|' + h.MANY + '|' + h.REFINE, s)) and (not plan['renew']):
            return ('SELECT', {}, dict(change, used='bound_detail', new={}))
        if action == 'SELECT' and (not who) and (not log['ambiguous_mentions']) and (not log['mentioned']) and (not log['offered']) and (len(log['ambiguous_offers']) == 1):
            # Ambiguous display text is only a filter. Never invent an object id.
            name = log['ambiguous_offers'][0]
            values = [v for v in c[field]['values'] if plain(v) == plain(name)]
            if len(values) == 1 and h.yes(h.DETAIL, s):
                return fresh({**parent, field: values[0]}, 'filter_by_label')
    if action == 'SELECT':
        return (action, delta, change)
    if not edit or intent not in ('ADD', 'REPLACE') or h.yes(h.CANCEL, s):
        return (action, delta, change)
    if action not in ('ADD', 'REPLACE', 'FRESH', 'KEEP', 'CLARIFY'):
        return (action, delta, change)
    patch = dict(delta)
    altered = False
    for k, v in edit.items():
        if k not in c or not closed(c[k]) or (not isinstance(v, str)):
            continue
        cv = canonical(c[k], v)
        if not cv or (k in patch and (not edited(c[k], cv, patch[k]))):
            continue
        literal = explicit(c[k], cv, s)
        agreement = k in prior and (not edited(c[k], cv, prior[k]))
        if not literal and (not agreement or plan['reset'] or action == 'FRESH'):
            continue
        if not literal and k in parent and edited(c[k], cv, parent[k]) and (not h.yes(h.REFORM, s)):
            continue
        if k in patch and explicit(c[k], patch[k], s):
            continue
        if k in parent and (not edited(c[k], cv, parent[k])) and (action != 'FRESH'):
            continue
        if action in ('KEEP', 'CLARIFY') and (not literal):
            continue
        patch[k] = cv
        altered = True
    if altered and usable(c, patch):
        if action == 'FRESH':
            return fresh(patch, 'request_delta')
        mode = 'REPLACE' if intent == 'REPLACE' or action == 'REPLACE' else 'ADD'
        return (mode, patch, dict(change, used='request_delta', new=patch))
    return (action, delta, change)


def verify_child(c, old, proposal, a, b, prior, action, change, log, turn, plan, ok, why):
    if not h.present(b) or not usable(c, proposal):
        return (ok, why)
    if change.get('used') == 'filter_by_label':
        if len(b['ids']) != 1 or not set(b['ids']) <= set(a['ids']):
            return (False, 'ambiguous_handle')
    if action in ('SELECT', 'EXCLUDE', 'REMOVE') or plan['reset'] or equal_ids(prior, b):
        return (ok, why)
    # Existing exact conditions evidenced by the current user must not be removed by cleanup.
    if h.present(prior):
        for k, v in old.items():
            if not closed(c[k]) or wildcard(c[k], v) or k in proposal:
                continue
            if explicit(c[k], v, userturns(turn)) and (not h.yes(NEG + '|' + h.CANCEL, plain(userturns(turn)))):
                return (False, 'live_condition')
    if change['used'] == 'request_delta' and (not h.present(prior)) and covered(c, change['new'], proposal):
        return (True, 'supported_delta')
    return (ok, why)
