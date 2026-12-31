"""Check direct user evidence for predicate edits."""
import re
from ..host import digest
from . import evidence44 as original
from .types39 import plain, typed, errors, same
from .candidate43 import focus, NEG
from .polarity43 import CONTRACTION
# Accept only direct user predication. Never infer exclusion from a negation anywhere else.
SPLIT = r"[\n,;.!?，。；！？]|\b(?:but|however)\b|但是|不过"
BAN = r"\b(?:unless|if|whether|maybe|instead|rather|nor|might|why|what if|used to|no longer|only|previously|didn't|without|stop|cancel|forget|ignore|change my mind|actually|actually not|except)\b|如果|假如|是否|可能|以前|原本|不再|并非|取消|算了|除外|不只是"
NEGATE = r"(?:\b(?:i|we)\s+(?:do not|don['’]t)\s+(?:want|like|need|choose|accept)|(?:^|\bplease\s+)(?:avoid|exclude)|(?:^|我|请)(?:不要|不想要|不喜欢|排除))\s*(?:any\s+|the\s+)?$"
ALLOW_ALT = r"(?:(?:\b(?:either|prefer|want|accept|allow|choose|like|need)\s+)|(?:要|选|可以|接受|希望))$"


def proof(c, h, prior, proposed, card, text, before, after):
    p = c[h]
    if p['kind'] != 'enum' or p.get('identity'):
        return
    a = typed(p, prior[h])
    b = typed(p, proposed[h])
    if not a or not b or a[0] != 'equal_to' or (b[0] not in ('not', 'one_of')):
        return
    fact = card['facts'].get(h)
    if not fact or fact['kind'] != 'lexical' or (not same(p, fact['value'], proposed[h])):
        return
    spots = fact['spans']
    if len(spots) != len(b[1]) or {v['canonical'] for v in spots} != set(b[1]):
        return
    s = plain(text)
    start = spots[0]['start']
    end = spots[-1]['end']
    sentence = re.split(r"(?:[.?!。？！;；]|\.(?!\d))", s[:start])[-1] + s[start:end] + re.split(r"[.?!。？！;；]", s[end:])[0]
    if re.search(BAN, sentence) or re.search(r"\b(?:keep|retain|quote|quoted|says?|said|told|previously|hypothetical|example)\b|仍要|保留|举例|原来|他说|她说", sentence):
        return
    left = re.split(SPLIT, s[:start])[-1].lstrip()
    right = re.split(SPLIT, s[end:])[0]
    if re.search(BAN, left + ' ' + right) or re.search(NEG, right) or CONTRACTION.search(right):
        return
    if re.search(r"\b(?:and|or|instead|except|unless|only|but not)\b|或者|还是|除外|而非", right):
        return
    if b[0] == 'not':
        if b[1] != a[1] or not re.fullmatch(NEGATE, left):
            return
        if len(re.findall(NEG + '|' + CONTRACTION.pattern, left)) != 1:
            return
        if re.search(r"\b(?:just|really|necessarily|both|either|ask|say|said|told)\b|不是|并不|未必|没说", left):
            return
        if set(before['ids']) & set(after['ids']):
            return
        return 'explicit_exclusion'
    if len(spots) != 2 or not set(a[1]) < set(b[1]):
        return
    if not set(before['ids']) < set(after['ids']):
        return
    gap = s[spots[0]['end']:spots[1]['start']].strip()
    if gap not in ('or', '或', '或者', '或是') or re.search(NEG, left) or CONTRACTION.search(left):
        return
    if not re.search(ALLOW_ALT, left):
        return
    return 'local_alternatives'


def parent(c, before, proposed, initial, event, valid, scope, topic, aliases, record, enabled):
    base = original.parent(c, before, proposed, initial, event, valid, scope, topic, aliases, record, enabled)
    if not enabled or base[:2] != (False, 'preserve') or (not valid):
        return base
    if before.keys() != proposed.keys() or errors(c, before) or errors(c, proposed):
        return base
    if not initial['ok'] or not event['ok'] or (not event['ids']) or (not initial['ids']):
        return base
    k = [h for h in before if not same(c[h], proposed[h], before[h])]
    if len(k) != 1:
        return base
    text, _ = focus(scope['active'], topic)
    kind = proof(c, k[0], before, proposed, record, text, initial, event)
    if not kind:
        return base
    return (True, kind, dict(prior=base[1], field=k[0], evidence=digest(record)))

class Experimental:
    propose = staticmethod(original.propose)
    transition = staticmethod(original.transition)
    child = staticmethod(original.child)
    parent = staticmethod(parent)
