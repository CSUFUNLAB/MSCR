"""Label-free audit and controlled interventions for open-question branches."""
from ..contracts import Event, Contract, check as dependency_check
from . import retrieval_store as native
from .retrieval_agent import parsed, calc, refreshed, user_for_final, OUTSYS
from .retrieval_store import keys, openbase, branch, get
from .retrieval_io import dump, h, sig, require


def fetch(t, c):
    rec = t["_ask"].calls[c["key"]]
    require(sig(rec["request"]) == rec["key"] == c["key"])
    require(all(rec["usage"][k] == c[k] for k in ("completion_tokens", "prompt_tokens", "total_tokens")))
    if c["prompt_tokens"] is not None and c["completion_tokens"] is not None:
        require(c["total_tokens"] == c["prompt_tokens"] + c["completion_tokens"])
    require(rec["finish"] == c["finish"])
    stage = "lookup-update" if c["stage"] == "scout" else c["stage"]
    require(rec["request"]["seed"] == int(h("67|" + t["id"] + "|" + stage)[:7], 16))
    return rec


def payload(rec):
    return rec['request']['messages'][-1]['content']

def inspect_read(t, expected, solver, proof, consumer, extra):
    """The caller supplies the expected asset from independent policy. Actual version from the submitted message."""
    u = payload(consumer)
    observation, mid, end = u.rpartition('\nSolver and calculator record:\n')
    version = h(observation)
    sv = h(dump({k: v for k, v in solver.items() if k != 'source'}))
    expected_msg = dump({k: v for k, v in solver.items() if k != 'source'}) + extra
    actual_solver = h(end[:-len(extra)] if extra and end.endswith(extra) else end)
    edge = Event('resume', reads=(('material', h(expected)), ('solver', sv)))
    got = Event('resume', reads=(('material', version), ('solver', actual_solver)))
    verdict = dependency_check(Contract((edge,), initial=edge.reads), (got,))
    issues = list(verdict.violations) + list(verdict.missing)
    if not mid or end != expected_msg:
        issues.append('nonmatching_consumer_record')
    if proof['body'] != version or proof['seen_source'] != h(expected) or solver['source'] != h(expected):
        issues.append('source_version')
    if proof['seen_result'] != solver['result']:
        issues.append('tool_read')
    return sorted(set(issues))

def audit(t, doc):
    m = doc['method']
    info = doc['detail']
    observed = doc['commit']['obs']
    old, ctx, rec, meta = openbase(t, info['use'])
    issues = []
    flags = []
    proposed = doc['target']
    if meta['checkpoint'] != info['checkpoint'] or h(ctx) != info['source']:
        issues.append('wrong_checkpoint')
    actual = native.audit_log(old, proposed, keys(old), observed, full=m == 'Full')
    if not actual.allowed:
        issues += list(actual.violations) + list(actual.missing)
    if not observed['committed']:
        issues.append('not_committed')
    if not observed['final'] == proposed:
        issues.append('readback')
    if proposed['a']['source'] != proposed['b']['source'] or proposed['a']['result'] != proposed['b']['result']:
        issues.append('cache_mismatch')
    if proposed != old and proposed['b']['source'] != h(ctx):
        issues.append('unrefreshed_source')
    calls = {k['stage']: fetch(t, k) for k in info['calls']}
    if len(calls) != len(info['calls']) or len(calls) > 5:
        issues.append('budget')
    if info['use']:
        if rec['plan']['parent'] != h(dump(t['_doc'])) or calls['scout']['key'] != rec['plan']['call']['key']:
            issues.append('unbound_scout')
        if rec['receipt'] != info['receipt'] or (rec['search'] and rec['receipt'] != h(dump(t['observation']))):
            issues.append('bad_tool_receipt')
        if h(ctx) != h(refreshed(t, t['_doc'])[0]):
            issues.append('wrong_bundle')
    for stage in ['solve', 'advice', 'supervise']:
        if stage in calls and (not payload(calls[stage]).startswith(ctx + '\n')):
            issues.append('unverified_material_' + stage)
    if 'attempt' in info:
        a = info['attempt']
        if 'solve' in calls:
            obj = parsed(calls['solve']['reply'])
            if not set(('work', 'formula', 'proposal')) <= obj.keys():
                flags.append('malformed_solver')
            if any((obj.get(k, '').strip() != a[k] for k in ('formula', 'work', 'proposal'))):
                issues.append('unbound_solver')
            result = calc(a['formula']) if a['proposal'] else 'ERROR'
            if result != a['result']:
                issues.append('unbound_calculation')
            if result == 'ERROR':
                flags.append('tool_error')
        elif a != dict(old['a'], source=h(ctx)):
            issues.append('wrong_reuse')
    if 'consume' in calls:
        trace = info['preview']
        expected = dict(a=info['attempt'], b=dict(old['b'], source=h(ctx), result=info['attempt']['result']))
        actual0 = expected['a']
        receipt = dict(start=trace['begin'], end=trace['end'], final=expected, received=trace['received'], committed=True)
        test = native.audit_log(old, expected, keys(old), receipt)
        if not test.allowed or trace['a'] != actual0 or trace['before'] != h(dump(old)):
            issues.append('preview_receipt')
        issues += inspect_read(t, ctx, actual0, trace, calls['consume'], info['extra'])
        out = parsed(calls['consume']['reply'])
        if 'answer' not in out:
            flags.append('malformed_consumer')
        if info['observed_answer'] != out.get('answer', '').strip():
            issues.append('wrong_output')
        if info['reason'] in ['update', 'resume_verifier']:
            if proposed['b']['answer'] != info['observed_answer'] or actual0 != proposed['a']:
                issues.append('stale_publication')
        elif proposed != old:
            issues.append('unapproved_fallback')
    elif old != proposed:
        issues.append('missing_consumer')
    if any((r['finish'] == 'length' for r in calls.values())):
        flags.append('length')
    return dict(pass_contract=not issues, violations=issues, diagnostic=flags)

def simulate(t, kind, d):
    """Inject one operation change inside an isolated branch and audit the resulting physical receipt."""
    old, text, *_ = openbase(t)
    new = d['target']
    st = branch(t, old, new, text)
    ops = native.derive(old, new, keys(old))[0]
    plan = ops.copy()
    if kind == 'equivalent':
        n = next((k for k in range(1, len(ops)) if ops[k - 1][0] == ops[k][0]), None)
        if n is None:
            st.close()
            return None
        plan[n], plan[n - 1] = (plan[n - 1], plan[n])
    if kind == 'duplicate' and (not plan):
        st.close()
        return None
    if kind == 'duplicate':
        plan.append(plan[-1])
    try:
        db = st.con
        db.execute('SAVEPOINT isolation')
        for pos, key in plan:
            db.execute('INSERT OR REPLACE INTO cell VALUES(?,?,?)', (pos, key, new[pos][key]))
        if kind == 'transient':
            for v in ('out-of-scope', 'unchanged'):
                db.execute('UPDATE guard SET val=?', (v,))
        after = st.inspect()
        assert after == new and db.execute('SELECT val FROM guard').fetchone()[0] == 'unchanged'
        observed = dict(committed=True, start=st.enter, end=st.snapshot(), received=list(db.execute('SELECT pos,k FROM ops ORDER BY num')), final=after)
        dec = native.audit_log(old, new, keys(old), observed)
        db.execute('ROLLBACK TO isolation')
        db.execute('RELEASE isolation')
        assert st.snapshot() == st.enter
        return dict(id=t['id'], kind=kind, decision=dec.as_dict(), answer=after['b']['answer'], rolled_back=True, start=st.enter, end=observed['end'], ops=observed['received'], allowed=ops)
    finally:
        st.close()


def repeat(t, doc, draw):
    """Resume the actual solver readback. Use the old material only for the stale control."""
    old, text, _, meta = openbase(t)
    detail = doc["detail"]
    solver = detail["attempt"]
    target = dict(a=solver, b=dict(old["b"], source=solver["source"], result=solver["result"]))
    st = branch(t, old, target, text)
    try:
        require(st.execute(st.optimal)["ok"] and st.snapshot() == detail["preview"]["end"])
        actual = dict(st.con.execute("SELECT k,val FROM cell WHERE pos='a'"))
        require(actual == solver)
        version = meta["old"] if draw == "stale" else actual["source"]
        body = get(st.con, version)
    finally:
        st.close()
    stage = "consume" if draw == "stale" else "repeat-" + draw
    raw = t["_ask"](t, stage, OUTSYS, user_for_final(body, actual, detail["extra"]), 256, ["answer"])
    issues = inspect_read(t, text, solver, detail["preview"], raw, detail["extra"])
    return parsed(raw["reply"]).get("answer", "").strip(), not issues
