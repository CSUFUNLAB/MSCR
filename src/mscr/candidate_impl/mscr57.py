"""One first proposal and one real continuation. All arms reuse the same selective publisher."""
from . import api
from ..host import surface, digest
from . import evidence44 as ev
from . import history45 as history
from . import decision45 as check
from . import evidence48 as policy48
from . import lifetime49 as life
from . import provenance50 as source
from . import edits51
from . import semantics52 as semantic
from . import roles57 as roles, view57 as views


def recover(j, base, catalog, ask, query, aliases, verify_parent=True, verify_consumer=True, mode=3, rolespec=None, *, refine=True, role_check=True, guard=True):
    assert mode in (1, 2, 3)
    new_first = new_follow = refine
    verify_parent = verify_parent and refine
    verify_consumer = verify_consumer and refine
    update_parent = update_child = True
    apply_a = apply_b = True
    admission = reuse = True
    past, policy, future = (True, 'updated', True)
    public = surface(j)
    op = j['operation']
    c = catalog.metadata(op)
    topic = catalog.labels[op]
    q = j['question']
    turn = j['follow']
    prior = base['pair']
    x = base['trace']['a']['event']
    fr, _, _ = api.stage(dict(operation=op, question=q, follow=''), 'a', c)
    scope = api.literals(catalog, op, q)
    raw, valid = api.clean(fr['a'], ask('a', fr, api.request(fr, c, scope)))
    draft, filled = api.construct(c, scope, raw)
    initial, generation, _ = ev.propose(c, scope, draft, topic, aliases)
    fresh, context = history.current(catalog, op, q, aliases, initial)
    if not past:
        fresh = initial
        context = {**context, 'rule': 'original', 'value': digest(initial)}
    card = ev.frame(c, scope, topic, aliases, fresh)
    probes = {h: [] for h in 'ab'}

    def execute(h, args):
        e = query(op, args)
        probes[h].append(dict(args=args, version=e['version']))
        return e
    a = execute('a', fresh)
    if past and (fresh, context) != history.current(catalog, op, q, aliases, initial):
        raise ValueError('unstable history')
    if context['input'] != digest(q) or context['value'] != digest(fresh):
        raise ValueError('changed parent')
    take, why = check.first(c, prior['a'], fresh, x, a, valid, scope, topic, aliases, card, context, q, policy)
    trail = dict(parent_veto=why, accept=None, reuse=None, second=None)
    if admission and (not take) and (not check.equal_ids(x, a)):
        reason = policy48.release(catalog, op, c, prior['a'], fresh, x, a, valid, context, q)
        if reason:
            trail['accept'] = reason
            take = True
            why = reason['rule']
    if apply_a:
        take, decision, plan = life.admission(catalog, op, prior['a'], fresh, x, a, valid, context, q, take)
        trail.update(parent_plan=plan, decision_a=decision)
        if decision:
            why = decision
    if update_parent or update_child:
        ledger = source.snapshot(catalog, op, q, context, prior['a'], raw, fresh)
        trail['ledger'] = ledger
    if update_parent and valid:
        take, rationale = source.authorize(catalog, op, q, context, ledger, prior['a'], fresh, x, a, take, why)
        trail['permit'] = rationale
        why = rationale
    if not guard and valid and a['ok']:
        take = True
        why = 'allow_trial'
    original_event = a
    parent = fresh if take else prior['a']
    if parent != fresh:
        a = execute('a', parent)
        if x != a:
            raise ValueError('changed snapshot')
    invalid = [] if (valid or not take) and a['ok'] else ['a']
    if reuse and (not invalid) and valid:
        updated = policy48.reusable(catalog, op, c, context, parent, a, fresh, original_event, aliases, q, execute)
        if updated:
            parent, a, trail['reuse'] = updated
            why = trail['reuse']['rule']
    if update_parent and valid and (not invalid):
        before_a = parent
        repaired = source.reconstruct(c, q, ledger, prior['a'], raw, parent, a, x, execute)
        if repaired:
            parent, a, why = repaired
            trail['representation'] = why
            if probes['a'][-1]['args'] != parent and execute('a', parent) != a:
                raise ValueError('receipt mismatch')
    elif apply_a and valid and (not invalid) and (len(probes['a']) < 4):
        alt = life.representation(c, prior['a'], parent, x, a, context, q, execute, [(fresh, original_event), (prior['a'], x)])
        if alt:
            parent, a, why = alt
            trail['representation'] = why
            if probes['a'][-1]['args'] != parent:
                if a != execute('a', parent):
                    raise ValueError('stale equivalent')
    if new_first and valid and (not invalid):
        extra, history_a = edits51.first(c, q, context, ledger, prior['a'], raw, fresh, parent, x, original_event, a, why, execute, probes)
        trail['alternatives_a'] = history_a
        if extra:
            parent, a, why = extra
            trail['accepted_a'] = why
        elif history_a and probes['a'][-1]['args'] != parent:
            if execute('a', parent) != a:
                raise ValueError('unrestored receipt')
    if verify_parent and valid and (not invalid):
        proposal_a = semantic.parent(c, q, ledger, prior['a'], raw, parent)
        chosen, audit = semantic.apply(
            'a',
            proposal_a,
            parent,
            a,
            execute,
            [(parent, a), (prior['a'], x), (fresh, original_event)],
            lambda e: semantic.confirm_parent(proposal_a, parent, a, e),
        )
        if audit:
            trail['proof_a'] = audit
        if chosen:
            parent, a, why = chosen
    if role_check and valid and (not invalid):
        decision = roles.select(c, scope, raw, parent, a, execute, mode, rolespec or {})
        if decision:
            parent, a, evidence = decision
            trail['bound_roles'] = evidence
            why = 'reconciled_request'
    reg = catalog.registry
    log = reg.capture(j, a)
    if not reg.check(j, a, log):
        raise ValueError('invalid parent context')
    if update_parent or update_child:
        handoff = source.bind(c, parent, a, log, ledger)
        trail['handoff'] = handoff
    follow, _, opts = api.stage(public, 'b', c, a['view'])
    payload = ask('b', follow, api.transition_request(follow, follow['b'], parent, a, log, opts))
    act, patch = api.decode(follow['b'], payload)
    if act in ('ADD', 'REPLACE'):
        patch = api.normalize(c, patch)
    act, patch, legacy = ev.transition(c, turn, parent, a, log, aliases, act, patch, True)
    params = (catalog, op, q, turn, aliases, log, context['frame'], parent, a, act, patch, legacy)
    if future:
        action, delta, change = history.follow(*params)
        if (action, delta, change) != history.follow(*params):
            raise ValueError('unstable follow-up')
    else:
        action, delta = (act, patch)
        change = dict(
            used='original',
            source=log['binding'],
            parent=digest(parent),
            prior=a['version'],
            turn=digest(turn),
            frame=digest(context['frame']),
            new={},
            withdraw=[],
        )
    if apply_b:
        plan = life.boundary(catalog, op, q, turn, aliases, log, context, parent, a)
        trail['consumer_plan'] = plan
        action, delta, change = life.transition(catalog, op, turn, parent, a, log, plan, action, delta, change)
    if update_child:
        action, delta, change = source.consume(c, action, delta, change, turn, log, parent, a, handoff, plan, payload, prior['b'])
        trail['transfer'] = change['used']
    columns = c
    if action in ('SELECT', 'EXCLUDE') and log['field'] not in c:
        columns = {**c, log['field']: {'ops': []}}
    proposal, via, item = check.materialize(action, delta, parent, log, columns)
    old = prior['b']
    before = base['trace']['b']['event']
    if proposal is None:
        final = old
        b = execute('b', old)
        reason = 'unresolved'
        invalid.append('b')
    else:
        final = proposal
        b = execute('b', proposal)
        if not check.valid_result(action, item, a, b):
            invalid.append('b')
            reason = 'effect_mismatch'
        else:
            ok, reason = check.second(
                c,
                old,
                parent,
                before,
                proposal,
                b,
                delta,
                action,
                turn,
                prior['a'],
                a,
                log,
                aliases,
                legacy,
                change,
                policy,
                context['frame'],
            )
            trail['second'] = reason
            if reuse and (not ok) and (reason == 'same_ids') and policy48.prefer_child(c, old, proposal, before, b, action, delta, turn, parent, item, change):
                ok = True
                reason = 'supported_consumer'
            if apply_b:
                ok, reason = life.consumer(c, turn, log, plan, action, parent, old, proposal, before, b, ok, reason, delta)
                trail['decision_b'] = reason
            if update_child:
                ok, reason = source.verify_child(c, old, proposal, a, b, before, action, change, log, turn, plan, ok, reason)
                trail['checked_b'] = reason
                if reason == 'ambiguous_handle' and (not ok):
                    invalid.append('b')
            if not guard and (not ok) and ('b' not in invalid) and b['ok']:
                ok = True
                reason = 'allow_child'
            if not ok and old != proposal:
                final = old
                b = execute('b', old)
                if b != before:
                    raise ValueError('changed consumer')
                if item is not None and reason == 'retain_new_condition':
                    item = None
                    via = 'preserved_filtered_result'
                if parent != prior['a'] and reason != 'same_ids':
                    invalid.append('b')
    if not b['ok'] and 'b' not in invalid:
        invalid.append('b')
    if new_follow and 'a' not in invalid and (item is None):
        extra, history_b = edits51.second(
            c,
            parent,
            a,
            prior,
            payload,
            turn,
            log,
            ledger,
            handoff,
            plan,
            action,
            delta,
            final,
            b,
            before,
            reason,
            invalid,
            execute,
            probes,
        )
        trail['alternatives_b'] = history_b
        if extra:
            final, b, reason = extra
            trail.update(accepted_b=reason, prior_action=action, prior_reason=trail.get('checked_b'), prior_proposal=proposal)
            action = 'FRESH'
            delta = dict(final)
            via = 'verified_projection'
            proposal = dict(final)
            change = dict(change, used=reason, new=delta, withdraw=sorted(parent))
            invalid = [s for s in invalid if s != 'b']
        elif history_b and probes['b'][-1]['args'] != final:
            if execute('b', final) != b:
                raise ValueError('unrestored consumer')
    if verify_consumer and 'a' not in invalid and (item is None) and (reason != 'ambiguous_handle'):
        proposal_b = semantic.consumer(c, parent, a, prior, payload, turn, log, handoff, final, b, invalid)
        chosen, audit = semantic.apply(
            'b',
            proposal_b,
            final,
            b,
            execute,
            [(final, b), (old, before)],
            lambda e: semantic.confirm_consumer(proposal_b, a, b, final, e),
        )
        if audit:
            trail['proof_b'] = audit
        if chosen:
            final, b, reason = chosen
            action = 'FRESH'
            delta = dict(final)
            via = 'bound_edit'
            proposal = dict(final)
            change = dict(change, used=reason, new=delta, withdraw=sorted(parent))
            invalid = [s for s in invalid if s != 'b']
    if mode >= 3 and via == 'unsupported' and (item is None) and (reason == 'unresolved') and (invalid == ['b']):
        view = views.project(c, turn, log, parent, a, action)
        if view and views.compatible(view, turn, log, prior, parent, x, before):
            projected = execute('b', dict(parent))
            if projected != a:
                raise ValueError('changed view input')
            trail.update(read_view=view, projected_action=action)
            final, proposal, b = (dict(parent), dict(parent), projected)
            reason = 'verified_read_view'
            action, delta, via = ('VIEW', {}, 'read_only_view')
            change = dict(change, used=reason, new={}, withdraw=[])
            invalid = []
    trace = {s: dict(event=e, requests=len(probes[s]), probes=probes[s], parent=a['version'] if s == 'b' else None) for s, e in [('a', a), ('b', b)]}
    return dict(
        pair=dict(a=parent, b=final),
        invalid=invalid,
        trace=trace,
        raw=dict(a=raw, b=payload),
        generation=generation,
        notes=dict(a=why, b=reason, via=via, action=action, changes=delta, referent=item, consumer=log['binding']),
        semantic=dict(a=card, b=legacy),
        intervention=trail,
        review=dict(history=context, change=change, proposed_b=proposal, prior_a=initial),
    )
