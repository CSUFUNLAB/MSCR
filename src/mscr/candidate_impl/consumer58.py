"""Pin withdrawn assignments to the selected parent, separately from its positive values."""
import re
from ..host import digest
from .types39 import plain, userturns, errors
from .roles57 import count, MIRROR, role_in_text


def body(x):
    return {k: v for k, v in x.items() if k != 'seal'}


def sealed(x):
    return dict(x, seal=digest(x))


def same(a, b):
    return isinstance(a, str) and isinstance(b, str) and bool(a.strip()) and (plain(a) == plain(b))


def affirm(turn):
    return bool(re.search(r'\b(?:yes|sure|that works|right|please do|correct|sounds good|go ahead|absolutely)\b|好的|可以|同意|没错|没问题|就这样', plain(turn)))


def licence(value, text, offer):
    if count(value, text):
        negative = r"(?:\b(?:not|never|except|exclude|avoid|without)(?:\s+(?:from|to|the))?\s+|不要|排除|不是|不去|不从)"
        if re.search(negative + re.escape(plain(value)) + r"(?![a-z0-9])", plain(text)):
            return 'negative'
        return 'user_value'
    if count(value, offer) and affirm(text):
        return 'accepted_offer'
    if re.search(r'\b(?:same|both|each|identical|round[ -]?trip)\b|都要|一样|相同|都是|往返', plain(text)):
        return 'shared_reference'
    return ''


def receipt(parent, event, turn, offer, withdrawals):
    entries = {k: v for k, v in withdrawals.items() if k not in parent}
    return sealed(dict(parent=digest(parent), version=event['version'], turn=digest(turn), offer=digest(offer), removed=entries))


def reason_map(pin, parent, event, proposed, turn, offer, schemas=None):
    if pin != sealed(body(pin)) or pin['parent'] != digest(parent) or pin['version'] != event['version'] or (pin['turn'] != digest(turn)) or (pin['offer'] != digest(offer)):
        raise ValueError('unbound withdrawal memory')
    result = {}
    for k, meta in pin['removed'].items():
        v = meta['value']
        owner = meta.get('kept')
        if not same(proposed.get(k), v):
            continue
        support = licence(v, userturns(turn), offer)
        if support == 'user_value' and owner and (count(v, userturns(turn)) == 1) and (not re.search(MIRROR, plain(turn))):
            spec = (schemas or {}).get(meta.get('schema'), {}).get('consensus')
            if role_in_text(userturns(turn), v, spec) == owner:
                support = ''
        if support:
            result[k] = support
        elif owner and same(parent.get(owner), v) and same(proposed.get(owner), v):
            result[k] = 'repeated_binding'
        elif owner:
            result[k] = 'role_changed'
        else:
            result[k] = 'unverified_reentry'
    return result


def apply(p, j, c, execute, schemas=None):
    info = p['intervention']
    old = info.get('bound_roles')
    if not old:
        return p
    a = p['pair']['a']
    b = p['pair']['b']
    event = p['trace']['a']['event']
    trail = p['trace']['b']
    if not (old['to_version'] == event['version'] == trail['parent'] and info['handoff']['args'] == digest(a)):
        raise ValueError('invalid withdrawal source')
    turn = j['follow']
    offer = j['announcement']
    pin = receipt(a, event, turn, offer, old['removed'])
    reasons = reason_map(pin, a, event, b, turn, offer, schemas)
    audit = info['expiry'] = dict(pin=pin, proposal=b, reasons=reasons, decision='unchanged')
    if not reasons:
        return p
    if p['invalid']:
        audit['decision'] = 'previously_blocked'
        return p
    expired = {h for h, v in reasons.items() if v in ('repeated_binding', 'negative')}
    if not expired:
        return p
    if 'negative' in reasons.values():
        # Deleting a positive filter need not implement an exclusion.
        p['invalid'].append('b')
        audit['decision'] = 'negation_needs_operator'
        return p
    if p['notes']['referent'] is not None or p['notes']['action'] in ('SELECT', 'EXCLUDE', 'VIEW'):
        p['invalid'].append('b')
        audit['decision'] = 'object_conflict'
        return p
    proposal = {h: v for h, v in b.items() if h not in expired}
    if not proposal or errors(c, proposal):
        p['invalid'].append('b')
        audit['decision'] = 'invalid_patch'
        return p
    # Reuse a valid receipt only for verification. Stage B itself is executed afresh.
    new = execute(j['operation'], proposal)
    trail['requests'] += 1
    trail['probes'].append(dict(args=proposal, version=new['version']))
    if not new['ok'] or not set(trail['event']['ids']) <= set(new['ids']):
        # A refused probe must leave the trace pinned to its actual last observation.
        restored = execute(j['operation'], b)
        if restored != trail['event']:
            raise ValueError('stale consumer')
        trail['requests'] += 1
        trail['probes'].append(dict(args=b, version=restored['version']))
        p['invalid'].append('b')
        audit['decision'] = 'refused_patch'
        return p
    audit.update(decision='pruned', before=trail['event']['version'], after=new['version'], pruned=sorted(expired))
    p['pair']['b'] = proposal
    trail['event'] = new
    p['notes'].update(action='FRESH', changes=proposal, b='expire_invalid_binding', via='bound_edit')
    p['review'].update(proposed_b=proposal, change=dict(p['review']['change'], new=proposal, withdraw=sorted(a), used='expire_invalid_binding'))
    return p


def validate(p, j, schemas=None):
    info = p['intervention']
    old = info.get('bound_roles')
    audit = info.get('expiry')
    if not old:
        return not audit
    if not audit:
        return False
    a = p['pair']['a']
    b = p['pair']['b']
    ev = p['trace']['a']['event']
    last = p['trace']['b']
    if ev['version'] != old['to_version'] or last['parent'] != ev['version']:
        return False
    pin = receipt(a, ev, j['follow'], j['announcement'], old['removed'])
    if audit['pin'] != pin:
        return False
    reasons = reason_map(pin, a, ev, audit['proposal'], j['follow'], j['announcement'], schemas)
    if audit['reasons'] != reasons:
        return False
    disputed = {h for h, v in reasons.items() if v in ('repeated_binding', 'negative')}
    if audit['decision'] == 'pruned':
        return 'negative' not in reasons.values() and bool(disputed) and (sorted(disputed) == audit['pruned']) and (b == {n: v for n, v in audit['proposal'].items() if n not in disputed}) and (last['event']['version'] == audit['after'])
    return b == audit['proposal'] and (not disputed or bool(p['invalid']))
