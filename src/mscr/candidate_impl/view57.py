"""A read-only projection over a versioned result. No new DB operators."""
import re
from ..host import resolve
from ..host import digest
from .types39 import plain, userturns
from .semantics52 import match
from .provenance50 import closed, form, NEG
from .edits51 import requests
from . import history45 as h
from ..host import valid_result


def project(c, turn, log, parent, a, action):
    # Can use only an explicit or unique public reference that is still current.
    if action not in ('SELECT', 'EXCLUDE') or log['field'] in c or (not a['ok']):
        return
    if a['version'] != log['receipt'] or digest(turn) != log['user']:
        return
    if digest({k: v for k, v in log.items() if k != 'binding'}) != log['binding']:
        return
    item, via = resolve(log)
    if item is None or item['id'] not in a['ids']:
        return
    t = plain(userturns(turn)).replace(plain(item['label']), ' ')
    if h.yes(h.NEW, t):
        return
    if via != 'explicit' and h.yes(h.MANY, t):
        return
    if action == 'SELECT' and h.yes(NEG + '|' + h.DECLINE, t):
        return
    # A named detail request is not a license to discard a simultaneous filter update.
    if any((k not in parent or form(parent[k]) != form(v) for k, v in requests(c, t, [parent]).items())):
        return
    if any((closed(p) and any((match(v, t) and (k not in parent or form(parent[k]) != form(v)) for v in p['values'])) for k, p in c.items())):
        return
    selected = [i for i in a['ids'] if (i == item['id']) == (action == 'SELECT')]
    if not selected:
        return
    if not valid_result(action, item, a, dict(ok=True, ids=selected)):
        return
    z = dict(item=item, via=via, action=action, binding=log['binding'], parent=digest(parent), receipt=a['version'], ids=selected)
    return dict(z, proof=digest(z))


def verify(j, p, c, reg):
    proof = p['intervention'].get('read_view')
    if not proof:
        return p['notes']['action'] != 'VIEW' and p['notes']['via'] != 'read_only_view'
    if p['notes']['action'] != 'VIEW' or p['notes']['via'] != 'read_only_view':
        return False
    a = p['trace']['a']['event']
    b = p['trace']['b']['event']
    if p['pair']['a'] != p['pair']['b'] or a != b or p['trace']['b']['parent'] != a['version']:
        return False
    log = reg.capture(j, a)
    if log != p['binding'] or p['notes']['consumer'] != log['binding']:
        return False
    if p['intervention'].get('projected_action') != proof['action']:
        return False
    return proof == project(c, j['follow'], log, p['pair']['a'], a, proof['action'])


def compatible(view, turn, log, prior, parent, old_first, old_second):
    # A read-only step cannot by itself justify replacing a previously live
    # search. Do not erase a narrower, accepted view backed by the offer.
    if prior['a'] != parent and old_first['ids']:
        return False
    if view['action'] != 'SELECT' or not h.yes(h.APPROVE, plain(userturns(turn))):
        return True
    extra = set(prior['b']) - set(parent)
    if extra and all((prior['b'].get(n) == v for n, v in parent.items())) and (view['item']['id'] in old_second['ids']) and all((match(prior['b'][n], log['message']) for n in extra)):
        return False
    return True
