"""Public, read-only recovery of unresolved consumers over live record sets.

A speech-act classifier never chooses a database key. The host derives all
allowable actions from receipts and dialogue. No task IDs, corpus switches,
model names or outcome labels participate in those decisions.
"""
import re, json, unicodedata, copy, functools
from ..host import digest
from . import resume60 as r
CHOOSE = r"\b(?:recommend(?:ation)?s?|suggest(?:ion)?s?|any one|one of (?:them|those|these)|pick (?:one|a|any|for)|choose (?:one|a|any|for)|(?:any|either) (?:one|is fine|will do|would do)|you (?:choose|pick)|surprise me)\b|推荐|随便一家|任选|帮我选|どれでも|おすすめ"
LIST = r"\b(?:list|options|choices|matches|results|how many|all of (?:them|those|these)|show (?:them|all)|repeat|same (?:ones|search|results|criteria))\b|哪些|几个|多少家|全部|这些|列出|一覧|何件"
OTHER = r"\b(?:else|other|another|different|alternative[s]?|excluding|except|exclude|avoid)\b|其他|其它|别的|另外|排除|他の|別の"
OPEN = r"\b(?:any(?:thing)?(?: is)?(?: fine| ok| okay| works| will do| would do)?|whatever|no preference|doesn['’]?t matter|don['’]?t (?:mind|care)|do not (?:mind|care)|either (?:is fine|one)|not (?:bothered|sure))\b|不限|都行|都可以|无所谓|こだわりません"
SAY_ONE = r"\b(?:only (?:one|1)|(?:found|have|is|was|got|see) (?:just )?(?:one|1) (?:\w+|match|option|result)|single (?:one|result|match|option))\b|只有一家|仅有一|只有一个|一件のみ"
ACCEPT = r"\b(?:that (?:will do|sounds|works|would be)|sounds (?:good|fine|great)|i(?:'ll| will) (?:take|choose)|go with|that one|yes please|(?:that|it) (?:is|looks) (?:fine|great|good))\b|就这|可以的|就它|それで"
DENY = r"\b(?:instead|without|never|except for|under|over|less than|more than|at least|at most|before|after|between|only|must|cheaper|closer|further|better|worse|earlier|later|restart|forget|switch|remove|drop|nearest|highest|cheapest|best|rating above|within)\b|不要|不想|换成|便宜点|至少|重新|最高|最近|最好|以外|以上|以下"
ORD = r"\b(?:first|second|third|last|former|latter|next|fourth|previous|penultimate)\b|第[一二三四五]|最后一个|前一个|上一个"
NEG = r"\b(?:no|none|not|neither|nothing|nobody|ignore|avoid|exclude)\b|n['’]?t\b|不要|没有|不想|排除|不要|違う"
BAD_MSG = r"\b(?:none|no (?:\w+ ){0,2}(?:match|found|available|results?)|sorry|unable|can(?:not|'t) find|not found|couldn['’]?t find|not (?:available|an option))\b|抱歉|找不到|未找到|没有|見つかりません"
REL = r"\b(?:it|its|their|there|that|this|they|those|them|him|her)\b|这家|那里|那家|它|这个|その|そこ"
ACK_ONLY = r"^(?:thank(?:s| you)(?: so much)?|great|ok(?:ay)?|bye|goodbye|yes|no|no thanks|谢谢|好的|ありがとう)[\W_]*$"
SWITCH = r"\b(?:also (?:need|find|want|look)|in addition|as well as|start again|start over|new (?:search|request)|unrelated|never mind|any more|i also|anything but|does not have)\b|另外还|顺便|换一个条件"


def hit(pattern, t):
    return bool(re.search(pattern, t, re.I))


def norm(text):
    t = unicodedata.normalize('NFKC', str(text)).casefold().replace('&', ' and ')
    return ' '.join(re.findall(r'[^\W_]+', t))


@functools.lru_cache(maxsize=128)
def index(entries):
    out = {}
    for uid, title in entries:
        word = norm(title)
        if len(word) >= 3 and (not word.isnumeric()):
            out.setdefault(word, []).append(uid)
    return out


def names(labels, text):
    """Require the whole visible name and uniqueness even outside a result page."""
    t = ' ' + norm(text) + ' '
    spans = []
    for w, ids in index(tuple(labels.items())).items():
        word = ' ' + w + ' '
        if word in t:
            for m in re.finditer('(?=' + re.escape(word) + ')', t):
                spans.append((m.start(), m.start() + len(word), ids))
    return {uid for i, z, ids in spans if not any((a <= i and b >= z and ((a, b) != (i, z)) for a, b, _ in spans)) for uid in ids}


def binding(labels, j, log, ea, initial):
    """A historical offer must still be identified in both service snapshots."""
    offered = names(labels, j['announcement']) | {u['id'] for u in log['offered']}
    explicit = names(labels, j['follow']) | {u['id'] for u in log['mentioned']}
    if log['ambiguous_mentions'] or log['ambiguous_offers']:
        return (None, 'ambiguous')
    if len(explicit) > 1 or len(offered) > 1:
        return (None, 'ambiguous')
    if explicit and offered and (explicit != offered):
        return (None, 'conflict')
    item = explicit or offered
    if item:
        uid = next(iter(item))
        if uid not in ea['ids'] or (not explicit and uid not in initial['ids']):
            return (None, 'stale')
        return (uid, 'user' if explicit else 'offer')
    if len(ea['ids']) == 1 and ea['ids'] == initial['ids'] and hit(SAY_ONE, j['announcement']):
        if not re.search(r"\b(?:one of|another|more than|at least|first)\b|\bor\b", j['announcement'], re.I):
            return (ea['ids'][0], 'unique_result')
    # Only an adjacent exchange which explicitly continues a reference.
    history = j['question'].split('\n')
    if len(history) >= 2 and history[-2].startswith('Assistant: ') and history[-1].startswith('User: '):
        message = history[-2][11:]
        turn = history[-1][6:]
        reply = j['announcement']
        prior = names(labels, message)
        if len(prior) == 1 and ea == initial and reply and hit(REL, reply) and hit(REL, turn) and (not hit(OTHER + '|' + NEG + '|' + DENY + '|' + r.MUTATE + '|' + SWITCH + '|' + ORD, turn + ' ' + reply + ' ' + message)) and (not hit(BAD_MSG, message)) and (not names(labels, turn + ' ' + reply)) and (not hit(r.BROAD + '|' + CHOOSE + '|' + LIST, turn + ' ' + reply)):
            target = next(iter(prior))
            if target in ea['ids']:
                return (target, 'adjacent_offer')
    return (None, 'no_item')


def eligible(p):
    return p['invalid'] == ['b'] and p['notes']['b'] == 'unresolved' and (p['notes']['via'] in ('missing', 'clarify'))


def candidates(j, base, p, cat):
    if not eligible(p):
        return ({}, 'outside')
    op = j['operation']
    reg = cat.registry
    c = cat.metadata(op)
    prior = base['pair']
    log = p['binding']
    n = p['notes']
    proof = p['intervention']
    plan = proof['consumer_plan']
    parent = p['pair']['a']
    ea = p['trace']['a']['event']
    initial = base['trace']['a']['event']
    if not r.current(c, j, base, p, reg):
        raise ValueError('inconsistent handoff')
    if not p['visible'] or not base['visible'] or base['invalid'] or proof.get('expiry') or proof.get('read_view') or n.get('referent') or (not parent) or (not ea['ok']) or (not ea['ids']) or (p['pair']['b'] != prior['b']) or (p['trace']['b']['event'] != base['trace']['b']['event']) or (not initial['ok']) or (not base['trace']['b']['event']['ok']) or any((set(y) - set(c) or r.errors(c, y) for y in (parent, *prior.values()))):
        return ({}, 'state_guard')
    if plan['reset'] or plan['retire'] or any((edge['status'] == 'expire' for edge in plan['fields'].values())):
        return ({}, 'expired')
    text = r.plain(r.userturns(j['follow']))
    msg = j['announcement']
    labels = reg.display[op][1]
    if not text or not msg or hit(ACK_ONLY, text) or hit(BAD_MSG, msg):
        return ({}, 'no_positive_evidence')
    if hit(r.MUTATE + '|' + DENY + '|' + SWITCH + '|' + ORD, text):
        return ({}, 'order_change_or_effect')
    if hit(r.MUTATE, msg) and (not hit(r.READ, text)):
        return ({}, 'possible_effect')
    uid, why = binding(labels, j, log, ea, initial)
    if why in ('ambiguous', 'conflict', 'stale'):
        return ({}, why)
    facts = r.terms(c, text, plan, parent, prior)
    if facts is None:
        return ({}, 'unclear_literal')
    remainder = text
    for value in facts.values():
        remainder = remainder.replace(r.plain(value), ' ')
    if uid:
        remainder = remainder.replace(r.plain(labels[uid]), ' ')
    if re.search(r'\d', remainder):
        return ({}, 'unbound_number')
    patch = {k: v for k, v in facts.items() if not r.same(c[k], parent.get(k), v)}
    old = {k: v for k, v in prior['b'].items() if not r.same(c[k], prior['a'].get(k), v)}
    if any((k not in prior['b'] for k in prior['a'])):
        return ({}, 'old_removal')
    if any((not r.same(c[k], facts.get(k), v) for k, v in old.items())):
        return ({}, 'old_delta')
    if parent != prior['a']:
        if set(prior['a']) - set(parent) and initial['ids']:
            return ({}, 'dropped_live_condition')
        for k, v in parent.items():
            if r.same(c[k], prior['a'].get(k), v):
                continue
            if not r.mentions(v, r.userturns(j['question'])):
                return ({}, 'new_unbacked_filter')
    proposed = {**parent, **patch}
    if r.errors(c, proposed) or not proposed:
        return ({}, 'bad_arguments')
    choices = {}

    def add(tag, basis, ref=None):
        choices[tag] = dict(intent=tag, basis=basis, object=ref, args=proposed, patch=patch, facts=facts)
    if hit(OTHER, text) or (n['action'] == 'EXCLUDE' and (not (hit(OPEN, text) and (not patch)))):
        if not hit(OTHER, text) or not uid or len(ea['ids']) < 2:
            return ({}, 'missing_exclusion_target')
        if patch or old or hit(r.STOP + '|' + NEG, text) or (why == 'unique_result'):
            return ({}, 'mixed_exclusion')
        add('OTHER', why, uid)
    elif patch:
        if hit(NEG + '|' + REL + '|' + OPEN, text) or why == 'user':
            return ({}, 'mixed_filter')
        if any((not r.closed(c[k]) or not r.mentions(v, text) or (not any((r.same(c[k], v, x.get(k)) for x in (prior['b'], plan['renew'])))) for k, v in patch.items())):
            return ({}, 'unbacked_filter')
        add('FILTER', 'explicit_delta')
    else:
        if not isinstance(p['raw']['b'], dict) or n['changes'] or any((v not in (None, '') for v in ((p['raw']['b'] or {}).get('edits') or {}).values())):
            return ({}, 'pending_edit')
        if hit(OPEN, text) and (not uid) and (not facts) and (not old) and (not hit(r.BROAD, text)):
            # No-preference only when the question identifies an unbound attribute.

            def requested(k):
                if r.mentions(k.replace('_', ' '), msg):
                    return True
                if not r.closed(c[k]):
                    return False
                vs = {norm(v) for v in c[k]['values'] if r.mentions(v, msg)}
                return len([v for v in vs if not any((v != u and v in u for u in vs))]) >= 2
            missing = [k for k in c if requested(k)]
            if len(missing) == 1 and missing[0] not in parent and ('?' in msg or '？' in msg) and (not hit(r.MUTATE, msg)):
                add('OPEN', 'unbound_attribute')
        if not hit(NEG, text) and n['action'] != 'EXCLUDE':
            if uid and (hit(r.READ + '|' + ACCEPT + '|' + r.PICK + '|' + REL, text) or why == 'user'):
                add('FOCUS', why, uid)
            if why == 'no_item' and (not hit(r.SINGLE, text)) and (not hit(r.STOP, text)):
                if hit(CHOOSE, text):
                    add('CHOOSE', 'explicit_delegation')
                if hit(LIST, text):
                    add('LIST', 'collection_request')
    if not choices:
        return ({}, 'no_grounded_action' if uid else 'missing_item_or_permission')
    return (choices, 'review')


def project(labels, plan, ea, eb):
    """Selection is an output view. The live query itself remains unmodified."""
    ids = eb['ids']
    action = plan['intent']
    key = plan['object']
    if not eb['ok'] or not ids or len(ids) != len(set(ids)):
        return
    if action != 'FILTER' and ea != eb:
        return
    if action in ('FOCUS', 'OTHER') and key not in ids:
        return
    if action == 'FOCUS':
        out = [key]
    elif action == 'OTHER':
        out = [i for i in ids if i != key]
    elif action == 'CHOOSE':
        # Never use the first row as the identity of a previous offer.
        out = [min(ids, key=lambda i: (norm(labels[i]), i))]
    else:
        out = list(ids)
    if not out or any((not str(labels[i]).strip() for i in out)):
        return
    return dict(
        intent=action,
        ids=out,
        shown=[labels[i] for i in out[:3]],
        count=len(out),
        source=plan['basis'],
        bound=key,
        version=eb['version'],
    )


def apply(j, base, p, cat, query, plan, callid):
    op = j['operation']
    ea = p['trace']['a']['event']
    args = plan['args']
    eb = query(op, args)
    view = project(cat.registry.display[op][1], plan, ea, eb)
    if view is None:
        back = query(op, p['pair']['b'])
        if back != p['trace']['b']['event']:
            raise ValueError('snapshot drift')
        return r.failed(p, plan, eb, back)
    n = copy.deepcopy(p)
    tr = n['trace']['b']
    tr['event'] = eb
    tr['requests'] += 1
    tr['probes'].append(dict(args=args, version=eb['version']))
    n['pair']['b'] = dict(args)
    proof = dict(
        plan=plan,
        output=view,
        source=digest(p),
        checkpoint=digest(base['pair']),
        transcript=digest(j),
        binding=p['binding']['binding'],
        parent=ea['version'],
        response=digest(eb),
        review=callid,
    )
    n['intervention']['read_resolution'] = dict(proof, proof=digest(proof))
    n['notes'].update(
        action='FRESH' if plan['patch'] else 'KEEP',
        changes=plan['patch'],
        b='verified_consumer',
        via='executed_projection',
        referent=None,
    )
    n['review']['proposed_b'] = dict(args)
    n['review']['change'].update(used='verified_consumer', new=plan['patch'], withdraw=[])
    n['invalid'] = []
    return n
