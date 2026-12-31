"""Decide which constraints belong to a public request. No goal, task ids, scores or source names."""
import re
from . import history45 as h
from . import decision45 as old
from .types39 import plain, typed, same, errors, evidence, supported
from ..host import digest
# Independent, typed request constraints and identities have different lifetimes.
# These markers indicate continuity or a change of intent, regardless of tool.
QFORM = r'\b(?:is there|are there|do you have|would there be|can you find)\b|有没(?:有)?|是否有|能不能|有没有'
AMBIG = r'\b(?:unless|suppose|previously|hypothetical|maybe|if|rather than|except|either|without)\b|假如|如果|或许|可能|以前|原本|除外|排除|不要|不想|除了|或者'
PLURAL = r'\b(?:these|those|both|among|of them|previous results|those options)\b|这[两几些]|那[两几些]|这批|它们|其中|里面'


def corroborated(c, values, text):
    # Interrogative auxiliaries cannot provide a positive constraint.
    return supported(c, values, re.sub(QFORM, ' ', plain(text), flags=re.I))


def is_ref(p):
    return bool(p.get('spatial') or p['kind'] == 'entity')


def anchored(catalog, op, v, words):
    ids, ambiguous = catalog.registry.extract(op, words)
    if ambiguous or len(ids) != 1:
        return False
    return plain(catalog.registry.display[op][1][ids[0]]) == plain(v)


def contextual_reference(c, field, value, current, q):
    if not is_ref(c[field]) or not h.yes(h.LOCATION_LINK, plain(current)):
        return False
    for u in reversed(q.splitlines()):
        if not u.startswith(('Assistant:', 'User:')):
            continue
        hits = [s for s in c[field]['values'] if h.mentions(s, u)]
        if hits:
            return len(hits) == 1 and same(c[field], value, hits[0])
    return False


def referred(catalog, op, after, ids):
    # A referenced item is evidence for a lookup, not authority to change future preferences.
    if len(ids) != 1 or not after or (not after[0].startswith('Assistant:')):
        return False
    receipt, amb = catalog.registry.extract(op, after[0])
    if amb or list(receipt) != ids:
        return False
    later = next((r[5:].strip() for r in after[1:] if r.startswith('User:')), '')
    named, many = catalog.registry.extract(op, later)
    if many or (named and list(named) != ids):
        return False
    if not later or h.yes(h.DECLINE + '|' + h.NEW + '|' + AMBIG, plain(later)):
        return False
    return bool(named or (h.yes(h.POINT, plain(later)) and h.yes(h.DETAIL, plain(later))))


def release(catalog, op, c, previous, proposal, x, y, valid, frame, q):
    """Reconsider a veto only for a fully explained, independent search."""
    f = frame['frame']
    facts = f['values']
    active = f.get('text', '')
    text = plain(active)
    if not valid or not h.present(y) or (not facts) or (not proposal) or errors(c, proposal):
        return None
    if h.yes(h.DECLINE, text) and (not h.yes(h.NEW, text)):
        return None
    if f['act'] != 'search' or h.yes(AMBIG, text):
        return None
    fresh = h.yes(h.NEW + '|' + h.DISCARD, text)
    if h.yes(h.REFINE + '|' + PLURAL, text) and (not fresh) or h.yes(h.CANCEL, text):
        return None
    if f['trailing'] and frame['rule'] != 'prior_search':
        return None
    if not old.covered(c, facts, proposal):
        return None
    if any((c[k].get('identity') for k in proposal)):
        return None
    for k in proposal.keys() - facts.keys():
        if not contextual_reference(c, k, proposal[k], active, q):
            return None
    if not (h.yes(h.SEARCH + '|' + h.GOAL, text) or h.target(catalog, op, active) == op):
        return None
    if h.yes(h.LOCATION_LINK, text) and (not any((is_ref(c[k]) for k in proposal))):
        return None
    # Let an earlier reference expire only when nothing in this request points to it.
    changed = {k for k, v in previous.items() if not same(c[k], v, proposal.get(k))}
    if not changed and (not proposal.keys() - previous.keys()):
        return None
    kept = corroborated(c, previous, active)
    for k in changed:
        p = c[k]
        v = previous[k]
        if p.get('identity'):
            if anchored(catalog, op, v, active):
                return None
        elif k in kept:
            return None
        elif is_ref(p) and h.yes(h.LOCATION_LINK, text) and (not any((is_ref(c[g]) for g in proposal))):
            return None
        elif p['kind'] == 'list' and any((h.mentions(a, plain(re.sub(QFORM, ' ', active, flags=re.I))) for a in v.split())):
            return None
    if h.present(x):
        # Never broaden a nonempty entity query to a set that excludes its explicit subject.
        if any((c[k].get('identity') for k in previous)) and (not set(x['ids']) <= set(y['ids'])):
            return None
        if not fresh and (f['trailing'] or not h.yes(h.GOAL, text)):
            return None
        if h.yes(h.POINT, text) and (not fresh):
            return None
    return dict(rule='active_evidence', withdraw=sorted(changed), active=f['active'], support=sorted(proposal))


def match_frame(c, values, params):
    return set(values) == set(params) and old.covered(c, values, params)


def reusable(catalog, op, c, frame, chosen, event, raw, draft, aliases, q, probe):
    """Re-express a selection as a stable filter only under actual result equivalence.
    Never silently weaken a live condition or use a future turn to choose the parent.
    """
    f = frame['frame']
    facts = f['values']
    if not h.present(event) or not facts or f['act'] == 'named' or errors(c, facts):
        return None
    if any((c[k].get('identity') for k in facts)):
        return None
    text = f.get('text', '')
    if h.yes(AMBIG, plain(text)):
        return None
    if chosen == facts:
        return None
    if not old.covered(c, facts, chosen) and (not any((c[k].get('identity') for k in chosen))):
        return None
    active = corroborated(c, chosen, text)
    for k in chosen.keys() - facts.keys():
        if k in active or (is_ref(c[k]) and h.yes(h.LOCATION_LINK, plain(text))):
            return None
    if h.yes(h.LOCATION_LINK, plain(text)) and (not any((is_ref(c[k]) for k in facts))):
        return None
    if any((c[k].get('identity') and anchored(catalog, op, v, text) for k, v in chosen.items())):
        return None
    options = []
    # Prefer a complete reconstruction. Use a witnessed substitute only if the old
    # query already selected the exact object, and a later user referred to it.
    if match_frame(c, facts, raw) and old.equal_ids(draft, event):
        options.append((raw, 'grounded_request'))
    if raw != facts and set(facts) <= set(chosen):
        options.append((facts, 'stable_filters'))
    if f.get('trailing') and len(event['ids']) == 1 and any((c[k].get('identity') for k in chosen)):
        lines = q.splitlines()
        after = lines[f['active'] + 1:]
        reply = next((r for r in after if r.startswith('Assistant:')), None)
        if reply and referred(catalog, op, after, event['ids']):
            ids, amb = catalog.registry.extract(op, reply)
            if not amb and list(ids) == event['ids']:
                attrs = h.basic(c, plain(reply), aliases)
                replacement = {k: a for k, a in attrs.items() if k in facts and c[k]['kind'] in ('range', 'numeric') and (not same(c[k], a, facts[k]))}
                if len(replacement) == 1:
                    # The later query can retain a changed bound from the accepted
                    # object, only when the receipt proves the object set is unchanged.
                    options.append(({**facts, **replacement}, 'bound_observation'))
    checked = set()
    cost = 0
    for candidate, why in options:
        if candidate == chosen or not candidate or errors(c, candidate) or (digest(candidate) in checked):
            continue
        checked.add(digest(candidate))
        if candidate == raw:
            r = draft
        elif cost >= 2:
            continue
        else:
            r = probe('a', candidate)
            cost += 1
        if old.equal_ids(r, event):
            return (candidate, r, dict(rule=why, from_query=digest(chosen), to_query=digest(candidate), same_results=True))
    return None


def prefer_child(c, prior, proposal, before, after, action, delta, turn, parent, item, origin):
    """Pick the grounded representation among indistinguishable executable results."""
    if not proposal or errors(c, proposal) or (not h.present(after)) or (not old.equal_ids(before, after)):
        return False
    if prior == proposal:
        return False
    text = h.userturns(turn)
    fields = corroborated(c, prior, text)
    if any((not same(c[k], prior[k], proposal.get(k)) for k in fields)):
        return False
    if action == 'FRESH':
        return proposal == origin['new'] and (not any((c[k].get('identity') for k in proposal)))
    if action in ('REMOVE', 'EXCLUDE'):
        return False
    if action in ('ADD', 'REPLACE') and delta and old.covered(c, delta, proposal):
        # Only actual current edits count as evidence, not coincidentally preserved results.
        return set(delta) <= corroborated(c, delta, text) and all((k in delta or proposal.get(k) == parent.get(k) for k in proposal))
    return False
