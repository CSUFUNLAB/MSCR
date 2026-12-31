"""Generate alternatives from public value domains and rebase changes onto a committed request.
No external lookups here. Only probe() may execute these candidates on the service.
"""
from functools import lru_cache
import re
from ..host import digest
from .types39 import evidence, plain, errors, same, userturns, normalize
from . import history45 as h
from .provenance50 import canonical, closed, version, wildcard, kind, form, usable, NEG
from .decision45 import covered, equal_ids


@lru_cache(maxsize=8192)
def forms(vs):
    out = {}
    for v in vs:
        term = form(v)
        out[term] = None if term in out and out[term] != v else v
    return tuple(((x, y) for x, y in out.items() if y and len(x) >= 2 and (not x.isdecimal())))


def positive(p, v, words):
    if not v or not isinstance(v, str):
        return False
    if p['kind'] == 'range':
        return evidence(p, v, words)
    if p['kind'] == 'list':
        return all((h.mentions(a, words) for a in v.split()))
    if len(form(v)) < 2:
        return False
    return h.mentions(v, words) or (len(form(v)) >= 4 and form(v) in form(words) and (not form(v).isascii()))


def requests(c, words, supplies):
    """Detect unique unambiguous value mentions. Require field support for homonyms."""
    text = plain(words)
    compressed = form(words)
    if not text or h.yes(NEG, text):
        return {}
    options = {}
    labels = {}
    for k, p in c.items():
        if not closed(p):
            continue
        opts = {a: v for a, v in forms(tuple(p['values'])) if a in compressed and positive(p, v, text)}
        for a in list(opts):
            if any((a != b and a in b for b in opts)):
                del opts[a]
        if len(opts) == 1:
            a, v = next(iter(opts.items()))
            options[k] = v
            labels.setdefault(a, []).append(k)
    candidates = options.copy()
    for k, v in candidates.items():
        fields = labels[form(v)]
        endorsers = [i for i in fields if any((i in a and canonical(c[i], a[i]) == candidates[i] for a in supplies))]
        if len(fields) > 1 and endorsers != [k]:
            del options[k]
    return options


def canonical_args(c, args):
    return normalize(c, {k: canonical(c[k], v) or v for k, v in args.items() if k in c and isinstance(v, str) and v and (not wildcard(c[k], v))})


def add(c, options, p, why):
    if not p or not usable(c, p):
        return
    if any((p == prior for _, prior in options)):
        return
    options.append((why, dict(p)))


def choose(step, c, plans, selected, accepted, alternatives, execute, log):
    """Use at most two additional alternatives. Restore the selected receipt if needed."""
    tried = []
    chosen = None
    for label, candidate in plans:
        if candidate == selected:
            continue
        prior = next((x for q, x in alternatives if candidate == q), None)
        if prior is None:
            prior = execute(step, candidate)
        permitted = prior['ok'] and accepted(label, candidate, prior)
        tried.append(dict(rule=label, values=candidate, ok=bool(permitted), version=prior['version'], count=len(prior['ids'])))
        if permitted:
            chosen = (candidate, prior, label)
            if log[step][-1]['args'] != candidate and execute(step, candidate) != prior:
                raise ValueError('receipt changed')
            break
        if len(tried) == 2:
            break
    return (chosen, tried)


def first(c, q, ctx, ledger, prev, raw, draft, chosen, before, proposed, current, reason, execute, log):
    if version(ledger) != ledger['proof'] or ledger['input'] != digest(q):
        raise ValueError('unbound evidence')
    f = ctx['frame']
    users = h.users(q)
    latest = users[-1]
    anchor = max(ledger['reset'], f.get('active', -1) if f['act'] == 'search' else -1)
    utterances = h.users('\n'.join(q.splitlines()[anchor:]))
    text = ' '.join(utterances)
    vals = canonical_args(c, f['values'])
    choices = []
    observed = ledger['observations']
    # Maintain all constraints in a genuine query even if no object currently satisfies it.
    phrases = requests(c, latest, [prev, raw, draft, chosen])
    fresh = canonical_args(c, chosen)
    if not ledger['renewed'] and (not h.yes(NEG + '|' + h.CANCEL, plain(latest))):
        combined = dict(fresh)
        for k, v in phrases.items():
            if k in combined and (not h.yes(h.REFORM, plain(latest))):
                continue
            if k in prev or k in raw or (not h.present(current)) or (len(phrases) >= 2):
                combined[k] = v
        if combined != fresh:
            add(c, choices, combined, 'explicit_constraints')
    # If the active search matches, a downstream reference to one of its results can
    # be resolved as a handle without turning that subject into a filter.
    obj = [k for k in chosen if kind(c[k]) == 'object']
    if reason == 'chosen_subject' and obj and f['trailing'] and vals and (len(vals) >= 2):
        subject = chosen[obj[0]]
        if not positive(c[obj[0]], subject, f.get('text', '')) and subject in q and (not any((kind(c[k]) == 'object' for k in vals))):
            if h.present(proposed) and covered(c, vals, draft) and (not any((kind(c[k]) == 'object' for k in draft))):
                add(c, choices, draft, 'search_before_selection')
            add(c, choices, vals, 'search_before_selection')
    # Reconsider the actual checkpoint when simplification lost supported constraints.
    if h.present(before) and prev != chosen and (not h.yes(NEG, plain(latest))):
        missing = {k: v for k, v in prev.items() if not same(c[k], v, chosen.get(k))}
        if missing and (not ledger['renewed']) and all((k not in chosen for k in missing)):
            witnessed = [k for k, v in missing.items() if positive(c[k], v, text) and kind(c[k]) == 'filter']
            if len(witnessed) == len(missing):
                add(c, choices, {**fresh, **missing}, 'recover_supported')
    # If a single lookup failed, a true predicate value can be hidden among
    # assistant-only attributes in an otherwise invalid model draft.
    intact = bool(fresh and usable(c, fresh) and all((positive(c[k], v, text) for k, v in fresh.items())))
    if (not h.present(current) or not usable(c, chosen)) and (not intact):
        supported = {k: v for k, v in canonical_args(c, raw).items() if positive(c[k], v, text) and kind(c[k]) != 'object' and (not closed(c[k]) or canonical(c[k], v))}
        for k, v in list(supported.items()):
            if k in vals and (not same(c[k], vals[k], v)):
                supported.pop(k)
        base = {k: v for k, v in fresh.items() if positive(c[k], v, text) and kind(c[k]) == 'filter' and (not closed(c[k]) or canonical(c[k], v))}
        if supported or phrases:
            add(c, choices, {**base, **supported, **vals, **phrases}, 'grounded_projection')
        if vals and len(vals) >= 2:
            add(c, choices, vals, 'active_request')

    def authorize(label, p, event):
        if label == 'explicit_constraints' and (not h.present(current)):
            return h.present(event) or (not h.present(before) and (not errors(c, p)) and (len(phrases) >= 2) and covered(c, phrases, p))
        if not h.present(event):
            return False
        if label == 'search_before_selection':
            return not h.present(current) or set(current['ids']) <= set(event['ids'])
        if h.present(current):
            if equal_ids(event, current):
                return False
            if not set(event['ids']) <= set(current['ids']):
                return False
        if label == 'recover_supported' and (not covered(c, fresh, p)):
            return False
        return True
    return choose('a', c, choices, chosen, authorize, [(prev, before), (draft, proposed), (chosen, current)], execute, log)


def deltas(old, new):
    return ({k: v for k, v in new.items() if old.get(k) != v}, set(old) - set(new))


def second(c, parent, a, prior, raw, turn, log, ledger, handoff, plan, action, delta, final, b, before, reason, invalid, execute, probes):
    if version(handoff) != handoff['proof'] or handoff['args'] != digest(parent) or handoff['receipt'] != a['version'] or (log['user'] != digest(turn)) or (plan['binding'] != log['binding']) or (handoff['binding'] != log['binding']) or (handoff['ledger'] != ledger['proof']) or (version(ledger) != ledger['proof']):
        raise ValueError('unbound prior state')
    if action in ('SELECT', 'EXCLUDE') or not isinstance(raw, dict):
        return (None, [])
    text = plain(userturns(turn))
    old = prior['b']
    if not text or h.yes(NEG, text):
        return (None, [])
    new, removed = deltas(prior['a'], old)
    intent = raw.get('action')
    edits = raw.get('edits', {})
    if not isinstance(edits, dict):
        edits = {}
    clean = canonical_args(c, {k: v for k, v in edits.items() if isinstance(v, str) and plain(v) not in ('remove', 'null', 'none')})
    extra = requests(c, text, [old, clean, delta])
    renew = {k: v for k, v in plan['renew'].items() if k in c and kind(c[k]) != 'object'}
    changes = {}
    for k, v in {**new, **clean, **delta, **renew, **extra}.items():
        if k not in c or not isinstance(v, str) or kind(c[k]) == 'object':
            continue
        if not (k in renew or positive(c[k], v, text)):
            continue
        cv = canonical(c[k], v)
        if cv and (not same(c[k], cv, parent.get(k))):
            changes[k] = cv
    changes = canonical_args(c, changes)
    conflicts = set(parent) & set(changes)
    # Compare the inherited update, an explicit replacement and a withdrawal.
    # A stale version's full action is never copied as the default.
    revoked = {k for k, v in edits.items() if k in parent and isinstance(v, str) and (plain(v) == 'remove')}
    if action == 'REMOVE':
        revoked.update(set(delta) & set(parent))
    if intent == 'REMOVE':
        revoked.update((k for k in edits if k in parent and edits[k]))
    live = {k: v for k, v in parent.items() if k not in revoked}
    options = []
    if intent == 'REMOVE' or action == 'REMOVE' or h.yes(h.CANCEL, text):
        if revoked and (intent == 'REMOVE' or revoked <= removed):
            add(c, options, {**live, **changes}, 'withdraw_confirmed')
    if changes and (not plan['reset'] or conflicts or (not h.present(b))):
        # A selected object and any attributes attached to it expire when a
        # value that defined the old selection changes.
        shadow = {k for k in parent if kind(c[k]) == 'object' and k not in changes}
        if conflicts or plan['reset'] or (not h.present(a)):
            shadow.update((k for k, v in parent.items() if k not in changes and k not in ledger['constraints'] and (v in ledger['observations'].get(k, []))))
            carry = {k: v for k, v in live.items() if k not in shadow}
            add(c, options, {**carry, **changes}, 'replace_with_dependencies')
        if not plan['reset']:
            add(c, options, {**live, **changes}, 'edit_on_parent')
        if h.present(before) and covered(c, changes, old) and (not h.present(b) or 'b' in invalid):
            add(c, options, old, 'retain_current_edit')
    if not h.present(a) and (not h.present(b)) and (changes or revoked or removed):
        # A user can relax an empty request. The prior delta and the edit must
        # agree before we drop a field without a literal replacement.
        drop = removed & (revoked | set(edits))
        if drop and (intent == 'REMOVE' or drop <= revoked):
            add(c, options, {**{k: v for k, v in parent.items() if k not in drop}, **changes}, 'relax_empty')

    def authorize(label, p, event):
        if not h.present(event):
            return False
        if label == 'withdraw_confirmed':
            if set(p) & revoked:
                return False
            if not changes and (not set(a['ids']) <= set(event['ids'])):
                return False
        if changes and (not covered(c, changes, p)):
            return False
        if h.present(before) and covered(c, changes, old) and covered(c, changes, final) and ('b' not in invalid):
            if label != 'withdraw_confirmed' and (not conflicts or equal_ids(b, before)):
                return False
        if h.present(b) and (not equal_ids(b, event)):
            if any((k not in p and positive(c[k], v, text) for k, v in final.items() if k not in revoked)):
                return False
            if label != 'withdraw_confirmed' and (not conflicts) and covered(c, changes, final):
                return False
        if label == 'edit_on_parent' and (not conflicts) and (not revoked) and (not set(event['ids']) <= set(a['ids'])):
            return False
        if 'b' in invalid and (not (h.present(a) or changes or revoked)):
            return False
        return True
    return choose('b', c, options, final, authorize, [(old, before), (final, b)], execute, probes)
