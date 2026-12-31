"""Bind distinct semantic roles to evidence from the current user request.
Only loaded by the isolated recovery worker. No score, task ID or benchmark inputs.
"""
from collections import defaultdict
from contextvars import ContextVar
import re, json
from .types39 import plain, userturns, errors
from .provenance50 import closed, form, canonical, cue, NEG
from .semantics52 import match, align
from . import history45 as history
from . import candidate39
from ..host import digest
MIRROR = r"\b(?:not|never|neither)\b|不要|别把|\b(?:both|same|round[ -]?trip|each|return to|identical|all the)\b|相同|两者|一样|均为|往返|都是|各自|原地"


shared_review = ContextVar('shared_review', default=False)
_original_topic = history.target


def bound_topic(catalog, op, text):
    if shared_review.get():
        return _original_topic(catalog, op, text)
    s = plain(text)
    left = re.split(r'\b(?:near|close to|around|beside)\b', s, maxsplit=1)[0]
    if left != s and plain(catalog.labels[op]) in left:
        return op
    candidates = [(s.rfind(t), len(t), key) for key, label in catalog.labels.items() if (t := plain(label)) and t in s]
    if not candidates:
        return None
    rank = max((z[:2] for z in candidates))
    ties = [z[2] for z in candidates if z[:2] == rank]
    if op in ties:
        return op
    return ties[0] if len(ties) == 1 else None
_original_window = candidate39.active_window


def bound_window(question, topics, current):
    if shared_review.get():
        return _original_window(question, topics, current)
    by_display = {plain(label): label for label in topics.values() if plain(label)}
    return _original_window(question, by_display, plain(topics[current]))


def enable():
    # Bind the two original role-aware selectors within this private package.
    history.target = bound_topic
    candidate39.active_window = bound_window


def count(v, t):
    v = plain(v)
    t = plain(t)
    if not v:
        return 0
    pat = re.escape(v)
    if v.isascii():
        pat = r'(?<![a-z0-9])' + pat + r'(?![a-z0-9])'
    return len(re.findall(pat, t))


def clashes(c, args, text):
    if re.search(MIRROR + '|' + NEG, plain(text)):
        return []
    groups = defaultdict(list)
    for h, v in args.items():
        if h in c and closed(c[h]) and canonical(c[h], v) and (len(form(v)) > 1) and (not form(v).isdecimal()):
            groups[form(v)].append(h)
    out = []
    for fields in groups.values():
        val = args[fields[0]]
        if len(fields) < 2 or count(val, text) != 1:
            continue
        if sum((match(n.replace('_', ' '), text) for n in fields)) > 1:
            continue
        out.append(dict(value=val, roles=sorted(fields)))
    return out


def role_in_text(text, value, spec):
    """Relation markers adjacent to the value in user speech, never a column-name lookup."""
    if not spec or not spec.get('source') or (not spec.get('goal')):
        return None
    t = plain(text)
    v = plain(value)
    if count(v, t) != 1:
        return None
    hit = re.search(r'(?<![a-z0-9])' + re.escape(v) + r'(?![a-z0-9])' if v.isascii() else re.escape(v), t)
    prefix = t[:hit.start()].rstrip()
    if re.search(r'\b(?:from|leaving|departing|out of|originating at|starting at|starting in|sent by|provided by)$|(?:从|出发地是|来自|由|原来是|原先是)$', prefix):
        return spec['source']
    if re.search(r'\b(?:to|into|toward|towards|ending in|ending at|arriving in|arriving at|bound for|headed for|going for|delivered to)$|(?:到达|前往|目的地是|去|到|转给|发给|改为|变成)$', prefix):
        return spec['goal']
    return None


def role_edit(c, text, cur, raw, rolespec):
    changes = {}
    new = dict(cur)
    for z in clashes(c, cur, text):
        names = z['roles']
        term = form(z['value'])
        aligned = [n for n in names if n in raw and isinstance(raw[n], str) and (form(raw[n]) == term)]
        index = digest(public_pair(c, names))
        info = rolespec.get(index, {}).get('consensus')
        directed = role_in_text(text, z['value'], info)
        owner = directed or (aligned[0] if len(aligned) == 1 else None)
        if owner not in names:
            continue
        # Unrelated fields may share a generic value (e.g. two flags).
        if not directed and (not (info and info.get('source'))) and (not set(raw) < set(cur)):
            continue
        if not directed and (not (info and info.get('source'))) and all((len(c[n]['values']) < 3 for n in names)):
            continue
        for other in names:
            if other == owner:
                continue
            replacement = raw.get(other)
            if isinstance(replacement, str) and form(replacement) == term:
                replacement = None
            if replacement is not None:
                if not align(c[other], replacement, text):
                    continue
                new[other] = replacement
            else:
                new.pop(other)
            changes[other] = dict(kept=owner, basis='relation' if directed else 'one_span', value=z['value'], schema=index)
    return (new, changes)


def select(c, scope, raw, cur, event, execute, mode, rolespec):
    """Bounded single execution after resolving at most one ambiguous mention.
    Retire unsupported constraints only under explicit user support for the
    entire remainder and either a fresh independent request or an empty response. Do not synthesize a role.
    """
    text = userturns(scope['active'])
    if not text or not raw or errors(c, raw) or (not event['ok']):
        return
    new, edits = role_edit(c, text, cur, raw, rolespec)
    if mode >= 2 and all((closed(c[n]) for n in set(new) | set(raw))):
        # A grounded model subset and a new user request furnish different evidence.
        # If any dropped value occurs in the user's text, preserve it.
        dropped = set(new) - set(raw)
        turns = history.users(scope['active'])
        last = plain(turns[-1]) if turns else ''
        anchored = all((align(c[k], v, last) for k, v in raw.items()))
        standalone = anchored and (len(turns) == 1 or history.yes(history.GOAL, last)) and (not history.yes(history.REFINE + '|' + history.POINT, last))
        if dropped and (standalone or not event['ids']) and all((k in new and canonical(c[k], new[k]) == canonical(c[k], v) and align(c[k], v, text) for k, v in raw.items())) and (not re.search(MIRROR + '|' + NEG + '|' + history.DEICTIC, plain(text))):
            if all((not match(new[n], text) and (not align(c[n], new[n], text)) and (not history.evidence(c[n], new[n], text)) for n in dropped)):
                for n in sorted(dropped):
                    edits[n] = dict(basis='unconfirmed_constraint', value=new.pop(n))
    if not edits or not new or errors(c, new) or clashes(c, new, text):
        return
    trial = execute('a', new)
    if trial['ok'] and trial['ids'] and (not event['ids'] or set(trial['ids']) >= set(event['ids'])):
        return (new, trial, dict(removed=edits, from_version=event['version'], to_version=trial['version'], input=digest(text)))
    if execute('a', cur) != event:
        raise ValueError('failed to restore original result')


def public_pair(c, fields):
    return [[n, c[n].get('description', '')] for n in sorted(fields)]
