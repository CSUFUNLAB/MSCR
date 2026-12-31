"""Constraint provenance for exact-match tools. No task IDs, model metadata or reference states."""
from functools import lru_cache
import re
from ..host import digest
from .types39 import plain, userturns, errors
from . import history45 as hist
from .provenance50 import closed, canonical, wildcard, kind, form, version, NEG
from .edits51 import requests as literal_values
from .decision45 import equal_ids


def match(term, text):
    """Use token boundaries in whitespace languages, including non-catalogue literals."""
    term = plain(term)
    text = plain(text)
    if not term or len(form(term)) < 2 or form(term).isdecimal():
        return False
    if term.isascii():
        return bool(re.search(r'(?<![a-z0-9])' + re.escape(term) + r'(?![a-z0-9])', text))
    return form(term) in form(text)


@lru_cache(maxsize=16384)
def hints(vocabulary):
    """A whole constituent of an option is evidence only when it distinguishes that option."""
    parts = {}
    for value in vocabulary:
        for word in re.findall(r'[^\W_]+', plain(value)):
            if form(value) == form(word) or len(word) < (4 if word.isascii() else 2) or word.isdecimal():
                continue
            parts.setdefault(word, set()).add(value)
    return {k: next(iter(v)) for k, v in parts.items() if len(v) == 1 and sum((form(k) in form(other) for other in vocabulary)) == 1}


def identity(p, v):
    if not isinstance(v, str) or not v.strip() or (not closed(p)) or wildcard(p, v):
        return None
    return canonical(p, v) or v.strip()


def align(p, v, text):
    """Require user evidence in the selected turn. Model agreement alone is not support."""
    t = identity(p, v)
    if not t or not text or hist.yes(NEG + r'|\bnot\b', plain(text)):
        return None
    # Avoid choosing one side of an explicit multi-option request.
    if any((form(u) != form(t) and form(u) not in form(t) and match(u, text) for u in p['values'])):
        return None
    if match(t, text):
        return 'literal' if canonical(p, t) else 'verbatim'
    if not canonical(p, t):
        return None
    phrases = {x: z for x, z in hints(tuple(p['values'])).items() if match(x, text)}
    if set(phrases.values()) == {t}:
        return 'component'
    return None


def focused(c, text, slots):
    """Map only user-supported values. A partial match must already have a field assignment."""
    candidates = {}
    claims = {}
    if not text or hist.yes(NEG, plain(text)):
        return ({}, {})
    for k, p in c.items():
        if not closed(p):
            continue
        assigned = {y for slot in slots if (y := identity(p, slot.get(k)))}
        if not assigned:
            continue
        supported = {v: align(p, v, text) for v in assigned}
        supported = {v: e for v, e in supported.items() if e}
        if len(supported) != 1:
            continue
        v, why = next(iter(supported.items()))
        if why == 'verbatim' and (not all((slot.get(k) == v for slot in slots))):
            continue
        agrees = sum((identity(p, slot.get(k)) == v for slot in slots))
        if why == 'component' and len(slots) > 1 and (not (agrees > 1 or identity(p, slots[0].get(k)) == v)):
            continue
        candidates[k] = v
        claims[k] = dict(value=v, basis=why, sources=agrees)
    return (candidates, claims)


def parent(c, question, ledger, prior, raw, current):
    if version(ledger) != ledger['proof'] or ledger['input'] != digest(question):
        raise ValueError('unbound constraint input')
    users = [s[5:].strip() for i, s in enumerate(question.splitlines()) if i >= ledger['reset'] and s.startswith('User:')]
    if not users or hist.yes(NEG + '|' + hist.CANCEL, plain(users[-1])):
        return None
    # Build the most recent evidence first. Never use later dialogue or the assistant as an authority.
    supported = {}
    evidence = {}
    for age, text in enumerate(reversed(users)):
        if age and ledger['renewed']:
            break
        values, claims = focused(c, text, [raw, prior])
        for k, v in values.items():
            if k in supported:
                continue
            if age and raw.get(k) != v and (prior.get(k) != v):
                continue
            if age and k in current and (current[k] != v):
                continue
            if age and k not in current and (k not in raw):
                continue
            supported[k] = v
            evidence[k] = {**claims[k], 'age': age}
        if hist.yes(NEG + '|' + hist.CANCEL, plain(text)):
            break
    if not supported:
        return None
    chosen = dict(current)
    for k, v in supported.items():
        # A span already bound to another retained field cannot license a second one
        # merely because the catalogue reuses the same spelling.
        if any((i != k and form(u) == form(v) for i, u in current.items())):
            continue
        if evidence[k]['basis'] == 'verbatim' and (evidence[k]['age'] or any((i not in supported and i not in current for i in raw))):
            continue
        # An older value can be inherited only if the proposed query still requests it.
        if k in chosen and chosen[k] != v and (evidence[k]['age'] or match(chosen[k], users[-1])):
            continue
        if k not in chosen and evidence[k]['age']:
            if identity(c[k], raw.get(k)) != v or identity(c[k], prior.get(k)) != v:
                continue
            if any((i not in current and i not in supported for i in raw)):
                continue
        if k not in raw and k not in current and (evidence[k]['basis'] != 'literal'):
            continue
        chosen[k] = v
    if not chosen or chosen == current or errors(c, chosen):
        return None
    # No new condition may be backed solely by a change in result cardinality.
    gains = {k for k, v in chosen.items() if current.get(k) != v}
    if not gains or not gains <= set(evidence):
        return None
    return dict(args=chosen, why='retain_supported_predicate', evidence=evidence, changed=sorted(gains))


def confirm_parent(plan, current, pre, event):
    if not event['ok']:
        return False
    added = set(plan['changed'])
    # A pure extension is a conjunction. Enforce containment even when both return no rows.
    if added.isdisjoint(current) and pre['ok'] and (not set(event['ids']) <= set(pre['ids'])):
        return False
    if not event['ids'] and pre['ids']:
        if not all((plan['evidence'][k]['basis'] in ('literal', 'component', 'verbatim') for k in added)):
            return False
        if any((plan['evidence'][k]['age'] and plan['evidence'][k]['sources'] < 2 for k in added)):
            return False
    return True


def fresh_changes(c, text, raw, old, parent, selected):
    """A replacement has to be present in the live message and point to an unambiguous option."""
    seed = {k: v for k, v in raw.items() if k in c and isinstance(v, str) and (plain(v) not in ('remove', 'null', 'keep', 'none', ''))}
    grounded, claims = focused(c, text, [seed, old])
    explicit = literal_values(c, text, [seed, old, selected])
    for k, v in explicit.items():
        if k not in parent and k not in seed and (k not in old) and (k not in selected):
            continue
        if match(v, text) and k not in grounded:
            grounded[k] = v
            claims[k] = dict(value=v, basis='literal', sources=0)
    # Do not reassert the condition mentioned as the subject of a withdrawal.
    return ({k: v for k, v in grounded.items() if parent.get(k) != v}, claims)


def consumer(c, parent, event, prior, payload, turn, log, handoff, selection, outcome, invalid):
    if version(handoff) != handoff['proof'] or handoff['args'] != digest(parent) or handoff['binding'] != log['binding'] or (log['user'] != digest(turn)) or (handoff['receipt'] != event['version']):
        raise ValueError('expired parent')
    if not parent or not isinstance(payload, dict) or (not event['ok']):
        return None
    intent = payload.get('action')
    if intent not in ('REMOVE', 'REPLACE', 'ADD', 'FRESH', 'KEEP'):
        return None
    edits = payload.get('edits', {})
    if not isinstance(edits, dict):
        return None
    text = userturns(turn)
    if not text:
        return None
    old = prior['b']
    support = prior['a']
    if hist.yes(NEG, plain(text)) and intent != 'REMOVE':
        return None
    current_empty = not event['ids']
    additions, proof = fresh_changes(c, text, edits, old, parent, selection)
    replace = set(additions) & parent.keys()
    marked = {k for k, v in edits.items() if k in parent and isinstance(v, str) and (plain(v) == 'remove')}
    omitted = {k for k in parent if k not in old and k in support and (support[k] == parent[k])}
    mentioned = {k for k, v in parent.items() if closed(c[k]) and match(v, text)}
    revoke = set()
    if intent == 'REMOVE' and len(marked) == 1:
        revoke = marked
    elif intent == 'REMOVE' and marked and (len(marked & omitted) == 1):
        revoke = marked & omitted
    elif current_empty and (not additions) and (intent == 'REPLACE'):
        specified = {k for k, v in edits.items() if k in parent and isinstance(v, str) and (plain(v) in ('null', 'remove'))}
        if len(specified) == 1 and (specified <= mentioned or specified <= omitted):
            revoke = specified
        elif len(mentioned) == 1 and mentioned <= omitted:
            revoke = mentioned
    if revoke & replace:
        return None
    if current_empty:
        if not revoke and (not replace):
            return None
        # Only allow in-place changes to filters on an existing request here.
        if any((kind(c[k]) != 'filter' for k in set(parent) | set(selection))):
            return None
        if any((k not in parent for k in additions)) and intent != 'ADD':
            return None
        if len(revoke) > 1 or (revoke and intent == 'ADD'):
            return None
        target = {k: v for k, v in parent.items() if k not in revoke}
        target.update(additions)
        label = 'withdraw_on_version' if revoke else 'substitute_on_version'
    else:
        if not additions or revoke or intent not in ('ADD', 'REPLACE'):
            return None
        if hist.yes(hist.DISCARD + '|' + hist.CANCEL, plain(text)):
            return None
        if any((kind(c[k]) != 'filter' for k in set(parent) | set(selection))):
            return None
        # Support a new explicit condition even if it is redundant in the current database.
        target = {**parent, **additions}
        if set(selection) - set(target):
            return None
        if any((target[k] != v and k not in additions for k, v in selection.items())):
            return None
        if target == parent:
            return None
        label = 'retain_explicit_change'
    if not target or errors(c, target):
        return None
    if target == selection and (not invalid):
        return None
    return dict(args=target, why=label, removed=sorted(revoke), updated=sorted(additions), evidence=proof)


def confirm_consumer(plan, parent, prev, selected, event):
    if not event['ok']:
        return False
    if not parent['ids']:
        if not event['ids']:
            return False
        if prev['ids'] and selected != plan['args'] and (not equal_ids(prev, event)):
            # Do not silently relax further than the declared withdrawal.
            if not plan['removed'] and (not set(event['ids']) <= set(prev['ids'])):
                return False
    elif not event['ids'] or not equal_ids(event, prev):
        return False
    return True


def apply(stage, plan, selected, current, execute, receipts, valid):
    """Only one additional alternative. Restore the active receipt after an unsuccessful probe."""
    if not plan:
        return (None, None)
    args = plan['args']
    reused = next((event for p, event in receipts if p == args), None)
    event = execute(stage, args) if reused is None else reused
    accepted = bool(valid(event))
    if reused is not None and accepted and (args != selected):
        if execute(stage, args) != event:
            raise ValueError('receipt changed')
    elif reused is None and (not accepted):
        if execute(stage, selected) != current:
            raise ValueError('receipt changed')
    log = dict(**plan, accepted=accepted, replayed=reused is not None, version=event['version'], size=len(event['ids']))
    return ((args, event, plan['why']) if accepted else None, log)
