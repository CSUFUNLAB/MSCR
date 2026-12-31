"""Public, tool-scoped request reconstruction. No benchmark identifiers, labels, logs or scoring imports."""
import re
from functools import lru_cache
from ..host import digest
from . import evidence44 as sem
from .candidate43 import ASK, LINK, SHIFT, OR, CONTINUE
from .types39 import plain, userturns, typed, errors, same, mentions, evidence
from ..host import resolve
from .guard42 import role_in
# Three separate speech acts: start a search, constrain its result, ask about an object.
NEW = r"\b(?:start (?:over|again)|new (?:request|search)|from scratch|forget (?:that|everything)|different search|independent search)\b|重新(?:找|查|开始|搜)|从头|之前的条件都不要|另起|换个需求"
SEARCH = ASK + r"|\b(?:suggest|please show|which|list|any other)\b|有哪|有哪些|有没有|哪(?:个|家|些)|能否|给我来|安排|想要|查找|搜一下|帮忙|给.*选"
GOAL = r"\b(?:find|look for|looking for|recommend|suggest|search|want a|need a|show me)\b|找|推荐|想(?:要|去|吃|住|再)|打算|安排|介绍|需要|给.*来一|还有没|希望|请给"
REFINE = r"\b(?:these|those|them|among|same|keep|still|also|add|too|as well|retain|as before|additionally|unchanged)\b|这些|这几|那几|这两|之中|其中|里面|它们|这批|再加|追加|仍然|不变|照旧|保留|原来|前面|依然|还要|也要|同时|另外还|还得|其他条件"
DEICTIC = LINK + r"|\b(?:the local area|locally|local to|that area|in the area|in this area)\b|当地|这片|这一带|那边"
DETAIL = r"\b(?:what(?:'s| is| are)|where(?:'s| is)|when|which|how|tell me|detail|information|address|contact|number)\b|哪儿|在哪|多少|几点|什么|如何|怎样|怎么|地址|电话|联系方式|周边|附近|详情|信息|号码|发我|发给我|有啥|有哪些|怎么样"
POINT = sem.PRONOUN + r"|\b(?:its|this|that|the first|the latter)\b|这(?:个|一家|处|家|座|间|边|里|所|地方)|他家|它|该|此(?:处|家|地|店)|那(?:里|个|家)"
APPROVE = sem.SELECT + r"|\b(?:thanks|okay|great|sounds good|fine with me|good choice)\b|行[，,。！!啊吧]|可以[，,了啊。]|那好|那就|好啊|就这|就他|听你的|好[的吧][，,。！!]|没问题|谢谢"
MANY = r"\b(?:either|one of|both|all of|two of|these|those|which of)\b|两个|两家|哪个|哪家|几个|几家|选一|哪些|这些|那几|其中|都要"
DISCARD = r"\b(?:new search|another|somewhere else|instead|unrelated|something else|other place)\b|另(?:找|外|一)|重新|换(?:一|个|家)|再(?:找|给|帮|来|推荐)|还想|结束|接下来|最后|改天|明天|下次|不合适|别的|其他"
DECLINE = sem.REFERENCE_DENY + r"|\b(?:no thanks|reject|dislike|not suitable|not interested)\b|不合适|不满意|不太合适|不喜|别去|算了|换个"
ONLY = r"\b(?:just|only|solely)\b|只要|只需|仅限|仅保留"
CANCEL = r"\b(?:remove|forget|drop|withdraw|ignore|regardless of|any|no preference)\b|取消|去掉|不限|无所谓|不用考虑|都可以|不再要求"
LOCATION_LINK = r"\b(?:within|near(?:by)?|close to|around|beside)\b|周边|附近|旁边|周围|边上"
REFORM = r"\b(?:but|instead|rather|actually|change|make it)\b|改成|替换|而是|换成|改为"


def yes(r, s):
    return bool(re.search(r, s, re.I))


def lookup(c, h, v):
    return {plain(x): x for x in c[h]['values']}.get(plain(v))


def users(q):
    return [row[6:].strip() for row in q.splitlines() if row.startswith('User:')]


def present(e):
    return bool(e['ok'] and e['ids'])


def basic(schema, text, aliases):
    facts = sem.extract(schema, text, aliases)
    return {h: v['value'] for h, v in facts.items() if not schema[h].get('identity') and schema[h]['kind'] != 'entity'}


def target(catalog, op, text):
    # A source name before 'near' does not name the requested output type.
    s = plain(text)
    left = re.split(r'\b(?:near|close to|around|beside)\b', s, maxsplit=1)[0]
    if left != s and plain(catalog.labels[op]) in left:
        return op
    names = [(s.rfind(plain(n)), k) for k, n in catalog.labels.items() if plain(n) in s]
    return max(names)[1] if names else None


def names_in(catalog, text):
    found = []
    for n in catalog.labels:
        ids, amb = catalog.registry.extract(n, text)
        if amb:
            return []
        labels = catalog.registry.display[n][1]
        found.extend(((n, labels[k]) for k in ids))
    return found


def relation(c, txt, record):
    """Only bind a unique entity-valued field. Never use an arbitrary result's position."""
    if not record:
        return {}
    src, label = record
    fits = [(h, v) for h, p in c.items() if p['kind'] == 'entity' and (v := lookup(c, h, label))]
    if len(fits) > 1:
        fits = [(h, v) for h, v in fits if plain(src) in plain(h)]
    return dict(fits) if len(fits) == 1 else {}


def neighbor(catalog, op, text, history):
    c = catalog.metadata(op)
    if not yes(LOCATION_LINK, plain(text)):
        return {}
    named = names_in(catalog, text)
    if len(named) > 1:
        return {}
    if named:
        x = plain(text)
        z = plain(named[0][1])
        i = x.find(z)
        if i < 0 or not (yes(LOCATION_LINK, x[i + len(z):i + len(z) + 9]) or yes(LOCATION_LINK, x[max(0, i - 18):i])):
            return {}
        return relation(c, text, named[0])
    if not yes(POINT + '|' + LINK, plain(text)):
        return {}
    for line in reversed(history.splitlines()):
        vals = names_in(catalog, line)
        if len(vals) > 1:
            return {}
        if vals:
            return relation(c, text, vals[0])
    return {}


def _task_frame(catalog, op, history, aliases):
    """Track the last search for the active service, before seeing any future messages."""
    c = catalog.metadata(op)
    lines = history.splitlines()
    last = None
    events = []
    for i, msg in enumerate(lines):
        if not msg.startswith('User:'):
            continue
        text = msg[5:].strip()
        x = plain(text)
        kind = target(catalog, op, text)
        if kind and kind != op:
            continue
        entities = names_in(catalog, text)
        # Remove names before matching numbers and vocabulary embedded in a proper noun.
        body = x
        for _, label in entities:
            body = body.replace(plain(label), ' ')
        facts = basic(c, body, aliases)
        attached = neighbor(catalog, op, text, '\n'.join(lines[:i]))
        # Lists or nearby-object details are not a new filter by themselves.
        explicit = bool(facts) and (kind == op or yes(GOAL, x) or any((c[h]['kind'] == 'list' or role_in(h, c[h], x) for h in facts)))
        if not explicit and (not (attached and kind == op and yes(GOAL, x))):
            if not last and len(entities) == 1 and (entities[0][0] == op) and yes(DETAIL, x):
                h = catalog.registry.display[op][0]
                last = dict(i=i, values={h: entities[0][1]}, act='named', msg=text)
            continue
        update = bool(last and yes(REFINE, x) and (not yes(NEW, x)))
        if update:
            values = {**last['values'], **facts, **attached}
        else:
            values = {**facts, **attached}
        if not values or errors(c, values):
            continue
        last = dict(i=i, values=values, act='refine' if update else 'search', msg=text)
        events.append((i, digest(values)))
    if last is None:
        return dict(values={}, act='missing', trailing=False, active=-1, trace=events)
    tail = lines[last['i'] + 1:]
    return dict(
        values=last['values'],
        act=last['act'],
        active=last['i'],
        trace=events,
        text=last['msg'],
        trailing=any((s.startswith('User:') for s in tail)),
    )


def current(catalog, op, q, aliases, prior):
    c = catalog.metadata(op)
    frame = task_frame(catalog, op, q, aliases)
    values = frame['values']
    last = plain(users(q)[-1])
    f = frame['act']
    proposed = dict(prior)
    rule = 'original'
    if values and frame['trailing'] and (yes(DETAIL, last) or target(catalog, op, last) not in (None, op)):
        # A request for attributes of an already produced item is not a new search.
        # Do not discard active changes from the last user turn.
        more = basic(c, last, aliases)
        if (not more or target(catalog, op, last) not in (None, op)) and (not (yes(GOAL, last) and target(catalog, op, last) == op)):
            proposed = dict(values)
            rule = 'prior_search'
            # An explicitly requested subject can survive a separate subsequent lookup.
            for h, v in prior.items():
                if c[h].get('identity') and mentions(v, last) and (target(catalog, op, last) != op) and yes(LOCATION_LINK, last) and (not yes(POINT, last)):
                    proposed[h] = v
    elif values and f == 'search' and (not frame['trailing']):
        places = {h: v for h, v in values.items() if c[h]['kind'] == 'entity'}
        if places and yes(GOAL, last):
            proposed = dict(values)
            rule = 'bound_relation'
        elif yes(GOAL, last) and (not yes(REFINE + '|' + DEICTIC, last)) and (yes(DISCARD + '|' + SHIFT, last) or (target(catalog, op, last) == op and any((target(catalog, op, row) not in (None, op) for row in users(q)[:-1])))):
            # A standalone search can retire unsupported old filters, but must not lose
            # a partially expressed interval or a second grounded current requirement.
            if all((h in values or not evidence(c[h], v, last) for h, v in proposed.items())):
                proposed = dict(values)
                rule = 'active_search'
    if yes(DEICTIC, plain(' '.join(users(q)[-2:]))):
        for h, p in c.items():
            if not p.get('spatial') or h in proposed:
                continue
            for tx in reversed(users(q)):
                hits = [v for v in p['values'] if mentions(v, tx)]
                if not hits:
                    continue
                if len(hits) == 1:
                    proposed[h] = hits[0]
                    rule = 'local_reference'
                break
    if not proposed or errors(c, proposed) or proposed == prior:
        proposed = dict(prior)
        rule = 'original'
    return (proposed, dict(rule=rule, frame=frame, input=digest(q), value=digest(proposed)))


def follow(catalog, op, q, turn, aliases, log, frame, parent, ev, mode, patch, legacy):
    """Reconstruct the change relative to the actual parent. Explicit edits may start a new request."""
    if log['receipt'] != ev['version'] or log['user'] != digest(turn):
        raise ValueError('stale parent')
    if digest({k: v for k, v in log.items() if k != 'binding'}) != log['binding']:
        raise ValueError('changed observation')
    c = catalog.metadata(op)
    s = plain(userturns(turn))
    subject, origin = resolve(log)
    rules = dict(
        used='original',
        source=log['binding'],
        parent=digest(parent),
        prior=ev['version'],
        turn=digest(turn),
        frame=digest(frame),
        new={},
        withdraw=[],
    )

    def emit(act, args, reason, removed=()):
        return (act, args, {**rules, 'used': reason, 'new': args, 'withdraw': sorted(removed)})
    if not s:
        return (mode, patch, rules)
    # One-field withdrawal is distinct from erasing the whole search.
    if yes(CANCEL, s):
        drop = [h for h in parent if role_in(h, c[h], s)]
        if len(drop) == 1 and (not yes(REFINE, s)) and (not basic(c, s, aliases)):
            return emit('REMOVE', {h: 'remove' for h in drop}, 'withdraw', drop)
    pointed = yes(POINT, s) or origin == 'explicit' or yes(APPROVE, s)
    relation_query = yes(LOCATION_LINK, s) and (target(catalog, op, s) == op or yes(GOAL, s))
    if subject and pointed and yes(DETAIL, s) and (not yes(DECLINE, s)):
        # Description of a purpose is not an additional filter on a confirmed item.
        accepted = yes(APPROVE, s) and yes(POINT, s)
        if (accepted or not yes(GOAL + '|' + DISCARD, s)) and (not yes(MANY, s)) and (not (relation_query and (not accepted) and yes(DISCARD, s))):
            if not yes(REFINE, s) and (not basic(c, s, aliases) or (accepted and (not yes(ONLY + '|' + GOAL, s)))):
                return emit('SELECT', {}, 'object_detail')
    body = s
    names = names_in(catalog, s)
    for _, name in names:
        body = body.replace(plain(name), ' ')
    facts = basic(c, body, aliases)
    rel = neighbor(catalog, op, s, q + '\nAssistant: ' + log['message']) if relation_query else {}
    # An implicit "among these" may refer to a list around an earlier object.
    previous = users(q)[-1]
    if yes(REFINE, s) and yes(LOCATION_LINK, plain(previous)) and yes(DETAIL, plain(previous)) and frame['trailing']:
        origin_rel = neighbor(catalog, op, previous, '\n'.join(q.splitlines()[:-1]))
        if origin_rel and facts and (target(catalog, op, previous) == op):
            return emit('FRESH', {**origin_rel, **facts}, 'related_set', parent)
    # Explicitly new intent may supersede an earlier search. Do not infer a new
    # search from the absence of repeated conditions.
    continuing = yes(REFINE, s) or yes(REFORM, s)
    detached = frame['trailing'] and (yes(DETAIL, plain(previous)) or target(catalog, op, previous) not in (op, None))
    standalone = detached and bool(facts) and (yes(GOAL + '|' + DISCARD, s) or target(catalog, op, s) == op)
    fresh = yes(NEW, s) or (not continuing and (standalone or (bool(rel) and relation_query) or (yes(DISCARD, s) and yes(GOAL, s) and (len(facts) >= 2) and (target(catalog, op, s) == op) and (not yes(DEICTIC, s)))))
    if rel and (not facts) and yes(POINT, s) and (not yes(GOAL, s)):
        fresh = False
    if not rel and facts and (set(facts) <= parent.keys()) and (not yes(NEW + '|' + ONLY, s)):
        if all((c[h]['kind'] in ('numeric', 'range', 'text') for h in facts)):
            fresh = False
    if fresh and (facts or rel) and (not errors(c, {**facts, **rel})) and (not yes(CANCEL, s)):
        # Don't silently reinterpret an explicitly selected object as a new filter.
        if not names or rel:
            return emit('FRESH', {**facts, **rel}, 'new_request', parent)
    return (mode, patch, rules)

# A display-only identifier cannot become a writable filter.

def task_frame(catalog, op, history, aliases):
    frame = _task_frame(catalog, op, history, aliases)
    permitted = catalog.metadata(op)
    outside = set(frame['values']) - set(permitted)
    if not outside:
        return frame
    # Keep named mentions as context, but they cannot become undeclared filters.
    if frame['act'] != 'named' or outside != {catalog.registry.display[op][0]}:
        raise ValueError('unexpected field')
    return dict(frame, values={h: v for h, v in frame['values'].items() if h in permitted})
