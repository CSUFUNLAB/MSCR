"""Regenerate a blocked read-only consumer against the live parent.
The old arguments, evidence for the new read, and failed action remain separately auditable.
"""
import copy, re
from ..host import digest
from . import history45 as hist
from .types39 import plain, userturns, errors, same, mentions
from .provenance50 import closed, form, kind, version, NEG, FAIL, PICK
from .edits51 import requests
from .lifetime49 import project
from ..host import resolve
from .actions38 import apply_action
from ..host import valid_result
# Speech acts only. No service name, field name, fixed filter value, or model identity.
MUTATE = r"\b(?:book(?:ing)?|reserve|purchase|buy|pay|cancel|order|send|submit|delete|edit|upload|download|transfer|charge|pay|change|create|update|sign up|register|call)\b|预订|订购|预约|下单|取消|支付|转账|发送|提交|删除|更改|登録|予約|変更|キャンセル"
VETO = r"\b(?:instead|else|another|other|different|alternatives?|except|without|not|never|no|none|avoid|exclude|remove|drop|switch|forget|regardless|either|unless|cheaper|closer|earlier|later|more than|less than|at least|at most|between|before|after|only|must|prefer|new search|anywhere|anything)\b|n['’]?t\b|换|不想|不要|排除|取消|去掉|不再|另一个|别的|其他|其它|不限|更便宜|之前|之后|至少|至多|ほか|他の|別の|違う"
READ = r"\b(?:what|when|where|which|who|how|tell me|details?|info(?:rmation)?|show me|list|suggest(?:ions?)?|recommend(?:ations?)?|options?|choices?|results?|anything available|more about|describe|can (?:i|you) (?:get|give|see|have)|could (?:i|you) (?:get|give|see|have)|give me|may i (?:have|get)|do (?:you|they) (?:have|know)|does (?:it|that)|is (?:it|there|that)|are (?:they|there|these)|repeat|again|unchanged|same (?:ones?|search|results?|filters?|criteria))\b|介绍|推荐|详情|信息|哪些|什么|多少|几点|请问|怎么样|告诉我|有没有|列出|照旧|不变|どこ|教えて|知りたい|ですか"
SET = r"\b(?:suggest(?:ions?)?|recommend(?:ations?)?|options?|choices?|results?|any of|available|which|list|how many|all|these|those|them|show me|are there|same (?:search|filters?|criteria)|repeat|unchanged)\b|推荐|哪些|几个|多少家|全部|这些|列出|几个|照旧|不变|一覧|何件"
SINGLE = r"\b(?:it|its|that one|this one|this place|that place|the former|the latter|the first|the last|the second)\b|它|他家|这家|那家|这个|那个|第一|最后|そこ|それ"
BROAD = r"\b(?:what about|how about|looking for|find me|need (?:a|an)|must have|with (?:a|an)|should (?:be|have)|i want (?:a|an)|i would like (?:a|an))\b|换成|我想找|需要一家"
OKAY = r"^(?:yes(?: please)?|please do|that works|sounds good|okay|ok|thanks?(?: you)?|thank you|好的|谢谢|可以|はい)[\s.,!?。！]*$"


def hit(pattern, t):
    return bool(re.search(pattern, t, re.I))


def spelling(c, x, y):
    return x.keys() == y.keys() and all((same(c[k], v, y[k]) for k, v in x.items()))


def terms(c, body, plan, parent, prior):
    # Never let a common literal pick a field or one value silently win over another.
    matches = {}
    owners = {}
    for k, spec in c.items():
        if not closed(spec):
            continue
        vs = [v for v in spec['values'] if form(v) and mentions(v, body)]
        vs = [v for v in vs if not any((form(v) != form(w) and form(v) in form(w) for w in vs))]
        if len(vs) > 1:
            return
        if vs:
            v = vs[0]
            matches[k] = v
            owners.setdefault(form(v), set()).add(k)
    hints = requests(c, body, [parent, prior['b']])
    for k, v in {**hints, **plan['renew']}.items():
        if k not in c or kind(c[k]) != 'filter' or (not mentions(v, body)):
            return
        if k in matches and (not same(c[k], v, matches[k])):
            return
        matches[k] = v
    for value, keys in owners.items():
        if len(keys) > 1:
            endorsed = [n for n in keys if n in plan['renew'] and same(c[n], plan['renew'][n], matches[n])]
            if len(endorsed) != 1:
                return
            for n in keys - set(endorsed):
                matches.pop(n, None)
    return matches
ALT = r"\b(?:alternatives?|another|anything else|something else|other (?:ones?|options?|choices?|places?|results?|matches?)|what else|some other|different (?:ones?|options?))\b|别的|其他|其它|另外一个|別の"
STOP = r"\b(?:instead|but|except|not|without|only|under|over|before|after|near|with|that (?:is|has)|prefer|less|more than|cheaper|later|earlier|closer)\b|不要|不想|便宜|更近|除了|更早|更晚"


def decide(c, j, base, p):
    """An edit that failed to bind is not an executable no-op. Derive a fresh alternative."""
    nt = p['notes']
    log = p['binding']
    proof = p['intervention']
    if p['invalid'] != ['b'] or nt['b'] != 'unresolved' or nt.get('referent') is not None:
        return
    if nt['via'] not in ('missing', 'clarify', 'no_changes', 'unsupported', 'multiple'):
        return
    if nt['action'] not in ('CLARIFY', 'SELECT', 'ADD', 'REPLACE'):
        return
    if proof.get('expiry') or proof.get('read_view'):
        return
    prior = base['pair']
    a = p['pair']['a']
    ea = p['trace']['a']['event']
    eb = p['trace']['b']['event']
    if base.get('invalid') or not p.get('visible') or (not base.get('visible')):
        return
    if p['pair']['b'] != prior['b'] or eb != base['trace']['b']['event']:
        return
    if not a or not ea['ok'] or (not ea['ids']) or (not eb['ok']):
        return
    if any((set(row) - set(c) or errors(c, row) for row in (a, prior['a'], prior['b']))):
        return
    bad_basis = log['ambiguous_mentions'] or log['ambiguous_offers'] or any((not r['present'] for r in log['mentioned'] + log['offered']))
    if bad_basis or log['mentioned']:
        return
    plan = proof['consumer_plan']
    if plan['reset'] or any((x['status'] == 'expire' for x in plan['fields'].values())):
        return
    if not isinstance(p['raw']['b'], dict) or p['raw']['b'].get('action') in ('INVALID', 'REMOVE', 'EXCLUDE'):
        return
    text = plain(userturns(j['follow']))
    if not text or hit(MUTATE + '|' + NEG + '|' + PICK + '|' + hist.NEW, text):
        return
    if hit(FAIL, plain(log['message'])):
        return
    facts = terms(c, text, plan, a, prior)
    if facts is None:
        return
    # A numeric change must be bound. Do not silently ignore a quantity or time.
    rest = text
    for v in facts.values():
        rest = rest.replace(plain(v), ' ')
    if re.search(r'\d', rest):
        return
    patch = {k: v for k, v in facts.items() if not same(c[k], a.get(k), v)}
    # An earlier candidate may carry a genuine later edit. Never discard that evidence.
    local = {k: v for k, v in prior['b'].items() if not same(c[k], prior['a'].get(k), v)}
    if any((k not in prior['b'] for k in prior['a'])):
        return
    if any((not same(c[k], facts.get(k), v) for k, v in local.items())):
        return
    if hit(ALT, text):
        # Never satisfy an exclusion by replaying an unfiltered list.
        if patch or local or plan['retire'] or hit(STOP, text) or nt['changes']:
            return
        if any((v not in ('', None) for v in (p['raw']['b'].get('edits') or {}).values())):
            return
        field = log['field']
        if field not in c or field in a or 'not' not in c[field]['ops']:
            return
        if len(log['offered']) != 1 or len(ea['ids']) <= 1:
            return
        out, via, item = apply_action('EXCLUDE', {}, a, log, c)
        if not out or not item or errors(c, out):
            return
        return dict(kind='exclude_live', args=out, facts=facts, patch={field: out[field]}, focus=item['id'], item=item, via=via)
    if hit(VETO, text):
        return
    proposal = {**a, **patch}
    if not proposal or errors(c, proposal):
        return
    if patch:
        # Require independent literal support for each new filter; do not promote an
        # attribute question into a preference or a selected object into a filter.
        if nt['via'] in ('multiple', 'unsupported') or hit(SINGLE, text):
            return
        if re.search(r"\b(?:does|is|are|what|how|where|whether|tell me)\b|是不是|是多少|怎么样|ですか", text):
            return
        if any((not closed(c[k]) or not mentions(v, text) for k, v in patch.items())):
            return
        if any((not same(c[k], prior['b'].get(k), v) and (not same(c[k], plan['renew'].get(k), v)) for k, v in patch.items())):
            return
        if not local and len(patch) != 1:
            return
        if log['offered'] and nt['action'] == 'SELECT':
            return
        return dict(kind='literal_delta', args=proposal, facts=facts, patch=patch, focus=None)
    if plan['retire'] or local or (not spelling(c, prior['a'], prior['b'])):
        return
    if any((v not in ('', None) for v in (p['raw']['b'].get('edits') or {}).values())):
        return
    if nt['changes'] or hit(BROAD, text):
        return
    # No additional filter. A set-valued read never asserts a single object.
    group = hit(SET, text) and (not hit(SINGLE, text))
    direct = hit(READ, text)
    unchanged = bool(facts and all((same(c[k], v, a.get(k)) for k, v in facts.items())))
    ack = hit(OKAY, text) and (not hit(MUTATE, plain(log['message']))) and bool(log['offered'])
    if not (direct or unchanged or ack):
        return
    if not group and len(ea['ids']) != 1:
        return
    if len(log['offered']) > 1 and (not group):
        return
    if nt['via'] == 'multiple' and (not group):
        return
    if not group and nt['via'] == 'unsupported' and (resolve(log)[0] is None):
        return
    focus = ea['ids'][0] if not group else None
    if focus and log['offered'] and any((v['id'] != focus for v in log['offered'])):
        return
    if a != prior['a']:
        # A corrected first request is only inherited when each added filter has
        # evidence and the checkpoint did not previously request a different result.
        for k, v in a.items():
            if same(c[k], prior['a'].get(k), v):
                continue
            if not (mentions(v, userturns(j['question'])) or plan['fields'][k]['authority'] == 'user'):
                return
        if not group and eb['ids'] and (ea['ids'] != eb['ids']):
            return
    return dict(kind='reread_set' if group else 'reread_one', args=dict(a), facts=facts, patch={}, focus=focus)


def current(c, j, base, p, reg):
    tr = p['trace']
    a = tr['a']['event']
    log = p['binding']
    proof = p['intervention']
    if tr['b']['parent'] != a['version'] or tr['a']['parent'] is not None:
        return False
    if log != reg.capture(j, a) or log['binding'] != p['notes']['consumer']:
        return False
    x = base['trace']['a']['event']
    if base['trace']['b']['parent'] != x['version'] or not reg.check(j, x, base['binding'], True):
        return False
    hand = proof['handoff']
    pl = proof['consumer_plan']
    parent = p['pair']['a']
    if hand['proof'] != version(hand) or hand['ledger'] != proof['ledger']['proof'] or version(proof['ledger']) != hand['ledger']:
        return False
    if hand['args'] != digest(parent) or hand['receipt'] != a['version']:
        return False
    if not hand['binding'] == pl['binding'] == log['binding']:
        return False
    try:
        project(pl, parent, a, j['follow'], pl['renew'])
    except (ValueError, KeyError):
        return False
    return True


def allow(plan, a, result):
    if not result['ok'] or not result['ids']:
        return False
    if plan['kind'] == 'exclude_live':
        return valid_result('EXCLUDE', plan['item'], a, result)
    if plan['kind'] == 'literal_delta':
        # Only a refinement must be a subset. Substitution has its own literal evidence.
        return True
    return a == result and (plan['focus'] is None or result['ids'] == [plan['focus']])


def compose(j, base, p, plan, new):
    n = copy.deepcopy(p)
    tr = n['trace']['b']
    a = p['trace']['a']['event']
    proposed = plan['args']
    tr['requests'] += 1
    tr['probes'].append(dict(args=dict(proposed), version=new['version']))
    if not allow(plan, a, new):
        return
    if plan['patch'] and (not set(plan['patch']) & set(p['pair']['a'])) and (not set(new['ids']) <= set(a['ids'])):
        return
    tr['event'] = new
    n['pair']['b'] = dict(proposed)
    seal = dict(
        old=digest(base['pair']),
        blocked=digest(p),
        block_reason=p['notes']['via'],
        parent=a['version'],
        consumer=new['version'],
        result=digest(new),
        scope=digest(p['pair']['a']),
        turn=digest(j),
        binding=p['binding']['binding'],
        plan=plan,
    )
    n['intervention']['revalidated_read'] = dict(seal, proof=digest(seal))
    n['notes'].update(
        action='FRESH' if plan['patch'] else 'KEEP',
        changes=plan['patch'],
        b=plan['kind'],
        via='executed_read',
        referent=None,
    )
    if plan['kind'] == 'exclude_live':
        n['notes'].update(action='EXCLUDE', via=plan['via'], referent=plan['item'], changes={})
    n['review']['proposed_b'] = dict(proposed)
    n['review']['change'].update(used=plan['kind'], new=plan['patch'], withdraw=[])
    n['invalid'] = []
    return n


def apply(j, base, p, cat, query, kind='record_set'):
    if kind != 'record_set' or not p['invalid']:
        return p
    c = cat.metadata(j['operation'])
    if not current(c, j, base, p, cat.registry):
        raise ValueError('stale input')
    plan = decide(c, j, base, p)
    if not plan:
        return p
    result = query(j['operation'], plan['args'])
    n = compose(j, base, p, plan, result)
    if n:
        return n
    # Keep a failed probe in the cost even when the previous block remains in force.
    back = query(j['operation'], p['pair']['b'])
    if back != p['trace']['b']['event']:
        raise ValueError('receipt drift during failed read')
    return failed(p, plan, result, back)


def failed(p, plan, result, back):
    n = copy.deepcopy(p)
    tr = n['trace']['b']
    tr['requests'] += 2
    tr['probes'].extend([dict(args=plan['args'], version=result['version']), dict(args=n['pair']['b'], version=back['version'])])
    n['intervention']['refused_read'] = dict(plan=plan, version=result['version'])
    return n


def verify(j, base, p, n, cat, query, kind='record_set'):
    if p == n:
        return 'revalidated_read' not in n['intervention'] and 'refused_read' not in n['intervention']
    if kind != 'record_set':
        return False
    try:
        c = cat.metadata(j['operation'])
        if not current(c, j, base, p, cat.registry) or not current(c, j, base, n, cat.registry):
            return False
        plan = decide(c, j, base, p)
        if not plan:
            return False
        # The shared transaction guard separately re-executes A, B and checks the versions.
        result = query(j['operation'], plan['args'])
        fresh = compose(j, base, p, plan, result)
        if fresh is None:
            fresh = failed(p, plan, result, p['trace']['b']['event'])
        return n == fresh
    except (ValueError, TypeError, KeyError, IndexError):
        return False
