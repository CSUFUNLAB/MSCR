"""Evidence for a value is specific to an admissible role. Normalize before checking a delta."""
from .types39 import *


def changes(c, proposed, prior):
    return {k for k, v in proposed.items() if not same(c[k], v, prior.get(k))}


def protect_parent(c, before, proposed, initial, event, valid, scope):
    if not valid or not event['ok']:
        return (False, 'invalid')
    if before == proposed:
        return (False, 'unchanged')
    if initial['ids'] and (not event['ids']):
        return (False, 'lost_all')
    bad = errors(c, before)
    newbad = errors(c, proposed)
    if newbad - bad:
        return (False, 'new_type_error')
    if initial['ids'] == event['ids'] and initial['ok'] and (not bad - newbad):
        return (False, 'same_ids')
    text = userturns(scope['active'])
    prior = supported(c, before, text)
    now = supported(c, proposed, text)
    linked = {h for h, vals in scope['hints'].items() if proposed.get(h) in vals}
    known = now | linked
    dropped = {k for k in prior if k not in known and (not same(c[k], before[k], proposed.get(k)))}
    if dropped:
        return (False, 'drops_supported')
    changed = changes(c, proposed, before)
    if changed - known:
        return (False, 'weak_new_value')
    if newbad:
        return (False, 'bad_typed_candidate')
    if not initial['ok'] or (bad and event['ids'] and known):
        return (True, 'repair_type')
    if not initial['ids'] and event['ids'] and known:
        return (True, 'resolve_empty')
    if now - prior or changed & linked:
        return (True, 'supported_addition')
    if any((h in changed and same(c[h], v, proposed.get(h)) for h, v in scope['literals'].items())):
        return (True, 'explicit_operator')
    if scope['reset'] and known and before.keys() - prior - (proposed.keys() - known):
        return (True, 'previous_task')
    if known and len(proposed.keys() - known) < len(before.keys() - prior):
        return (True, 'less_noise')
    if not changed and event['ids'] and known and (before.keys() == proposed.keys()):
        return (True, 'canonical_encoding')
    return (False, 'preserve')


def protect_child(c, base, parent, before, candidate, after, patch, action, turn, old_parent):
    if not after['ok']:
        return (False, 'invalid')
    if base == candidate:
        return (False, 'unchanged')
    if action in ('SELECT', 'EXCLUDE'):
        # An identified object cannot justify deleting a different filter grounded
        # in the current request. A previous read must also respect the exclusion.
        text = userturns(turn)
        explicit = supported(c, base, text)
        identity = {q for h, v in candidate.items() if c[h].get('identity') for q in parse(v)[1]}
        lost = [h for h in explicit if not c[h].get('identity') and base[h] not in identity and (not same(c[h], base[h], candidate.get(h))) and (not same(c[h], base[h], old_parent.get(h)))]
        if lost and before['ids'] and (action == 'EXCLUDE') and (set(before['ids']) <= set(after['ids'])):
            return (False, 'retain_new_condition')
        return (True, 'verified_identity')
    if before['ok'] and before['ids'] == after['ids']:
        if errors(c, base) and (not errors(c, candidate)):
            return (True, 'typed_equivalent')
        return (False, 'same_ids')
    if before['ids'] and (not after['ids']):
        return (False, 'lost_all')
    if action == 'REMOVE':
        return (True, 'requested_removal')
    if errors(c, candidate) - errors(c, base):
        return (False, 'new_type_error')
    txt = userturns(turn)
    old = supported(c, base, txt)
    now = supported(c, candidate, txt)
    # Only a value proved valid for the old role can veto its removal.
    for h in old:
        if h not in now and (not same(c[h], base[h], candidate.get(h))):
            return (False, 'lost_value')
    edited = changes(c, candidate, parent)
    if edited - now - base.keys():
        return (False, 'ungrounded_delta')
    if (edited & changes(c, candidate, base)) - now:
        return (False, 'ungrounded_value')
    carried = {h for h, v in parent.items() if same(c[h], v, candidate.get(h))}
    if not before['ok']:
        return (True, 'invalid_old')
    if action == 'KEEP' and parent == old_parent and before['ids']:
        return (False, 'no_change_requested')
    if now & changes(c, candidate, base):
        return (True, 'typed_edit')
    if errors(c, base) and (not errors(c, candidate)) and now:
        return (True, 'role_correction')
    if carried and carried & changes(c, candidate, base) and edited and (edited <= now) and (action in ('ADD', 'REPLACE')):
        return (True, 'restore_inherited')
    if parent != old_parent and carried and (edited <= now or not edited):
        return (True, 'new_parent')
    if now and len(candidate.keys() - parent.keys()) < len(base.keys() - parent.keys()):
        return (True, 'remove_noise')
    if not before['ids'] and after['ids'] and now:
        return (True, 'resolve_empty')
    if not changes(c, candidate, base) and base.keys() == candidate.keys() and now:
        return (True, 'canonical_encoding')
    return (False, 'weak_edit')
