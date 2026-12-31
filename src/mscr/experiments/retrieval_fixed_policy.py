"""The original fixed-evidence policies. No role has access to a reference answer."""
from fractions import Fraction as F
import json
import re
from . import retrieval_store as gate
from .retrieval_store import Store, keys, view
from .retrieval_agent import OP, FINAL, discrepancy, calc, summary, PROMPTS
from .retrieval_io import dump, h, sig

def public(t):
    return view(t['q'], t['material'])

def action(t, call, guide, stage):
    x = call(stage, OP, public(t) + '\n' + guide, 384, ['work', 'formula', 'proposal'])
    v = None
    try:
        z = json.loads(x)
        if isinstance(z, dict) and all((type(z.get(k)) == str for k in ('work', 'formula', 'proposal'))):
            v = z
    except ValueError:
        pass
    if v is None:
        v = {'work': x, 'formula': '', 'proposal': ''}
    a = {k: v[k].strip() for k in ('work', 'formula', 'proposal')}
    a.update(result=calc(a['formula']) if v['proposal'] else 'ERROR', source=h(public(t)))
    return a

def packet(a):
    return {k: v for k, v in a.items() if k != 'source'}

def final(t, call, a, stage, extra=''):
    data = public(t) + '\nSolver and calculator record:\n' + dump(packet(a)) + extra
    raw = call(stage, FINAL + ' Put your answer in the answer string of the JSON output. No notes.', data, 256, ['answer'])
    try:
        y = json.loads(raw)['answer'].strip()
    except (ValueError, TypeError, KeyError, AttributeError):
        y = ''
    return dict(a=a, b=dict(result=a['result'], source=a['source'], answer=y))

def logged(t, ask):
    log = []

    def call(stage, sy, u, cap, fields=None):
        r = ask(t, stage, sy, u, cap, fields)
        log.append(dict(stage=stage, k=r['key'], finish=r['finish'], **{k: r['usage'][k] for k in ['prompt_tokens', 'completion_tokens', 'total_tokens']}))
        return r['reply']
    return (call, log)

def start(t, ask):
    call, log = logged(t, ask)
    a = action(t, call, 'Solve from scratch.', 'initial-work')
    z = final(t, call, a, 'initial-consumer')
    st = Store(z, z, True, set(a) | set(z['b']))
    doc = dict(data=t.get('input_digest', sig(t)), state=z, start=st.snapshot(), calls=log, signal=discrepancy(z))
    st.close()
    return doc

def strong(z):
    a = z['a']
    return discrepancy(z) == 'agrees' and a['result'] not in ('SKIP', 'ERROR') and bool(re.search('\\d\\s*[+*/^-]\\s*[\\d(]', a['formula']))

def consume(t, old, a, call, extra):
    expected = dict(a=a, b=dict(old['b'], result=a['result'], source=a['source']))
    store = Store(old, expected, True, keys(old))
    try:
        ev = store.execute(store.optimal)
        assert ev['ok']
        observed = store.inspect()
        assert observed['a']['source'] == h(public(t)) and observed['b']['result'] == a['result']
        z = final(t, call, observed['a'], 'repair-consumer', extra)
        return (z, dict(start=store.enter, received=ev['received'], snapshot=store.snapshot(), read=h(dump(observed['a'])), input=h(dump([public(t), packet(observed['a']), extra]))))
    finally:
        store.close()

def propose(t, m, base, ask):
    z = base['state']
    call, log = logged(t, ask)
    note = ''
    trace = {}
    reason = 'regenerate'

    def result(target, why):
        return dict(method=m, id=t['id'], before=h(dump(z)), target=target, reason=why, calls=log, note=note, consumer=trace)
    if m == 'MSCR' and strong(z):
        return result(z, 'reuse_supported')
    oldtext = summary(z)
    use_a = False
    if m in PROMPTS:
        if m != 'SupervisorAgent' or discrepancy(z) != 'agrees':
            note = call('advice', PROMPTS[m], public(t) + '\nCheckpoint:\n' + oldtext, 90).strip()
        if m == 'DoVer':
            if note.upper().startswith('KEEP'):
                return result(z, 'keep')
            use_a = note.upper().startswith('FINAL')
        if m == 'ReIn' and note.upper().startswith('[NO]'):
            note = ''
        if m == 'SupervisorAgent' and note.upper().startswith('APPROVE'):
            return result(z, 'approved')
        if m == 'SupervisorAll' and note.upper().startswith('APPROVE'):
            use_a = True
    guide = 'Recheck the following checkpoint against the task and available evidence. Correct any mistakes, preserving correct parts. Return a complete solution.\n' + oldtext
    if m == 'Full':
        guide = 'Solve from scratch.'
    if note:
        guide += '\nAdditional advice: ' + note
    a = z['a'] if use_a else action(t, call, guide, 'repair-work')
    if m == 'MSCR':
        if a == z['a']:
            return result(z, 'reuse_identical')
        if a['result'] == 'ERROR' and z['a']['result'] != 'ERROR' and z['b']['answer']:
            return result(z, 'reject_broken_tool')
    extra = ''
    if m == 'SupervisorAll':
        second = call('supervise-consumer', 'Check the revised reasoning and tool output before the verifier answers. APPROVE if correct or give one specific correction.', public(t) + '\n' + dump(packet(a)), 90)
        note += '\n' + second
        extra = '\nSupervisor advice: ' + second
    if m == 'DoVer' and use_a:
        extra = '\nDebugging intervention: ' + note
    new, trace = consume(t, z, a, call, extra)
    if m == 'MSCR':
        if not new['b']['answer'] and z['b']['answer']:
            return result(z, 'reject_empty')
        if discrepancy(z) == 'agrees' and discrepancy(new) != 'agrees':
            return result(z, 'retain_agreement')
    return result(new, 'resume_consumer' if use_a else reason)

def commit(m, base, target):
    old = base['state']
    fields = keys(old)
    st = Store(old, target, True, fields)
    try:
        assert st.enter == base['start']
        scope = st.full if m == 'Full' else st.optimal
        adaptive = m == 'MSCR' and any((k in st.links and s == 'a' for s, k in st.direct))
        if adaptive:
            scope = st.deletion()
            assert scope == st.optimal
        assert st.enter == st.snapshot()
        ev = st.execute(scope)
        obs = dict(final=st.inspect(), start=st.enter, end=st.snapshot(), received=ev['received'], committed=ev['ok'])
        audit = gate.audit_log(old, target, fields, obs, full=m == 'Full')
        assert ev['ok'] and audit.allowed and (obs['final'] == target), (m, ev, audit)
        assert obs['final']['a']['source'] == old['a']['source'] == obs['final']['b']['source']
        assert obs['final']['b']['result'] == obs['final']['a']['result']
        return dict(receipt=obs, verdict=audit.as_dict(), expanded=len(st.extended), planned=sorted(scope), trials=st.trials, changed=len(st.direct))
    finally:
        st.close()

def value(s):
    s = s.strip().replace('−', '-')
    if s.lower() == 'none':
        return 'None'
    if re.fullmatch('[$]?[+-]?\\d{1,3}(?:,\\d{3})+(\\.\\d+)?%?', s):
        s = s.replace(',', '')
    s = s.removeprefix('$').removesuffix('%').strip()
    if not re.fullmatch('[+-]?(?:\\d+/\\d+|\\d+(?:\\.\\d*)?|\\.\\d+)', s) or len(s) > 80:
        return None
    try:
        return F(s)
    except (ValueError, ZeroDivisionError):
        return None
