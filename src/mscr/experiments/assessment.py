"""Post-execution grading, with no access from prompt or write selection code."""
from contextlib import closing
from .. import comparison, host, scope


def evaluate(row, ctx, target, runs, spec, pin, subsets):
    j, base = row["public"], row["initial"]
    query = ctx[1].query
    op = j["operation"]
    gold = {s: query(op, target[s]) for s in "ab"}

    def test(view):
        for s in 'ab':
            ev = query(op, view[s])
            yield int(ev['ok'] and ev['ids'] == gold[s]['ids'] and
                      (bool(ev['ids']) or view[s] == target[s]))
    x, y = test(base['pair'])
    options = {}
    if subsets and x != y and "MSCR" in runs:
        # Enumerate the complete grant, including empty and idempotent writes.
        bad = 'b' if x else 'a'
        with closing(host.workspace(spec, base['pair'], runs['MSCR'][0]['pair'])) as state:
            bound = sorted(state.extended)
            grant, _ = scope.capture(state, pin)
            executor = scope.Executor(state, grant)
            cache, any_ok, local_ok = {}, False, False
            for mask in range(1 << len(bound)):
                ops = frozenset(v for i,v in enumerate(bound) if mask >> i & 1)
                tx, view = executor.execute(ops)
                if ops != set(tx['received']) or host.digest(view) != tx['after']:
                    raise ValueError("Execution receipt mismatch")
                if tx['after'] not in cache:
                    cache[tx['after']] = all(test(view))
                if cache[tx['after']]:
                    any_ok = True
                    local_ok |= all(s == bad for s,_ in ops)
            options = dict(subsets=1 << len(bound), feasible=int(any_ok),
                           restricted=int(local_ok), needs_other=int(any_ok and not local_ok))
    for name,(p,v) in runs.items():
        verdict = comparison.score_attempt(j, base, p, v, target, query,
                                           keys=spec['a']['parameters']['properties'])
        a, b = (int(verdict['steps'][s]) for s in 'ab')
        issues = list(verdict['audit']['issues'])
        intent, binding = p['notes'], p['binding']
        ref, chosen = intent['referent'], v['seen']['selected']
        first, last = (p['trace'][s]['event']['ids'] for s in 'ab')
        if ref is not None:
            who = ref['id']
            direct = bool(binding['mentioned'])
            if ((binding['mentioned'] if direct else binding['offered']) != [ref]
                or not ref['present'] or who not in first or binding['ambiguous_mentions']
                or (not direct and binding['ambiguous_offers'])):
                issues.append('unresolved_identity')
            if intent['action'] == 'SELECT':
                if last.count(who) != 1 or chosen != [who]:
                    issues.append('selected_record')
            elif intent['action'] == 'EXCLUDE':
                if set(last) != set(first) - {who} or chosen:
                    issues.append('excluded_record')
            else:
                issues.append('unsupported_action')
        elif chosen:
            issues.append('unexpected_selection')
        pub, initial = int(v['published']), x*y
        if issues and pub and name != 'no_harness':
            raise ValueError(('Published with invalid process', row['key'], name, issues))
        match = pub*a*b
        bills = p.get('all_bills', p['bills'])
        choice = v['choice']
        opt = dict(subsets=0, feasible=0, restricted=0, needs_other=0)
        if name == 'MSCR':
            opt.update(options)
        yield dict(key=row['key'], dataset=row['dataset'], source=row['cohort'],
                   model=row['model'], start=row['start'], arm=name, initial_a=x, initial_b=y,
                   initial=initial, failed=1-initial, a=a, b=b, release=pub, matched=match,
                   fix=(1-initial)*match, harm=initial*(pub-match), rollback=initial*(1-pub),
                   last_only=pub*b*(1-a), last=pub*b, joint=match*int(not issues),
                   single=int(x!=y), preserved=int(x!=y and (x*a or y*b)),
                   writes=pub*len(v['tx']['ops']), planned=len(v['tx']['ops']),
                   positions=choice['positions'], probes=choice['tests'], temp=choice['temp'],
                   calls=len(bills), tokens=sum(r['tokens'] for r in bills),
                   queries=sum(t['requests'] for t in p['trace'].values()),
                   service_reads=v['service_reads'], issues='|'.join(issues),
                   process_invalid=int(bool(issues)), route=choice['route'],
                   check=pin, proposal=host.digest(p['pair']), result=host.digest(v),
                   helped_other=match*opt['needs_other'], **opt)
