"""Eight comparison arms on the same public information and two-call contract.

The advice, actor and verification stages are separate billable model calls.
Archived operation proposals and evaluation verdicts never enter the generator.
"""
import json
from .. import comparison, host
from ..candidate_impl import protocol as p, roles57
from . import guidance, shared
from .backend import parsed, seed

BASELINES = ("Direct", "Full", "DoVer", "ReIn", "Reflexion", "Self-Refine",
             "SupervisorAgent", "SupervisorAll")
AUTHOR = {"DoVer", "ReIn", "SupervisorAgent", "SupervisorAll"}


class Calls:
    def __init__(self, row, method, *, replay=None, backend=None):
        if (replay is None) == (backend is None):
            raise ValueError("Choose exactly one source of replies")
        self.key, self.model = row["key"], row["model"]
        self.bills, self.method = [], method
        self.backend, self.saved = backend, replay
        if replay is not None and replay["model"] != self.model:
            raise ValueError("Backbone mismatch")

    def __call__(self, stage, kind, request):
        slot = 'action' if kind == 'act' else 'advice41_' + kind
        sd = seed('common35', self.model, self.key, slot, stage)
        if self.saved is not None:
            seq = self.saved['order'][self.method]
            role, segment, token = seq[len(self.bills)]
            record = self.saved["calls"][token]
            if (role, segment, record['seed']) != (stage, kind, sd):
                raise ValueError(f"{self.method} {stage} {kind} ledger mismatch")
            if request is not None and host.digest(request) != record["prompt"]:
                raise ValueError(f"{self.method} {stage} {kind} prompt mismatch")
            reply = record["reply"]
        else:
            system, user, grammar, limit = request
            reply = self.backend.text(system, user, grammar=grammar, max_tokens=limit, seed=sd)
            record = self.backend.calls[-1]
            token = record["id"]
        self.bills.append(dict(role=stage, kind=kind, id=token, seed=sd, tokens=record["tokens"]))
        return reply.strip()

    def complete(self):
        if self.saved is not None and len(self.saved['order'][self.method]) != len(self.bills):
            raise ValueError("Unused archived calls")


def review_input(row, stage, frame, request, parent, view, force):
    base = row['initial']
    saved = base['pair'][stage]
    event = base['trace'][stage]['event']
    sy, text, _, _ = request
    observation = ('Provisional query ' + p.enc(saved) + '\nQuery response ' +
                   p.enc(event['view']) + '. The draft may already be correct.')
    body = comparison._guide(frame, stage, 'Full', None, parent, view)[1].rsplit('\n', 1)[0]
    prior = None
    if stage == 'b':
        body += '\nNext action interface:\n' + sy
        prior = dict(args=parent, observation=p.enc(view))
    r = dict(model=row["model"], body=body, inst=text.rsplit('\n', 1)[1], fn=frame[stage],
             args=saved, observation=observation, system=sy, temp=.8, prior=prior,
             error='Tool execution error' if not event['ok'] or stage in base['invalid'] else None)
    return dict(r, key=host.digest([row['key'], r, force])[:24], force=force)


def run_controller(method, record, calls, stage, controllers):
    """The default replay can consume previously frozen controller replies.

    Passing upstream checkouts causes the controller projects to execute anew.
    """
    supervisor = method.startswith("Supervisor")
    use_author = method in AUTHOR
    if use_author and controllers is None:
        if calls.saved is None:
            raise ValueError("Provide --controllers with the pinned author checkouts")
        z = calls.saved["bridge"][record["key"]]
        if not supervisor or z["reviewed"]:
            calls(stage, 'review', None)
        if supervisor and z['verifier']:
            calls(stage, 'verify', None)
        return z, []

    z = controllers(record) if use_author else {}
    if supervisor and not z['sup_calls']:
        return dict(changed=False, reviewed=False), []
    review = calls(stage, 'review', guidance.advise(method, record, z))
    if not use_author:
        return {}, [dict(text=review)]
    attr = {'DoVer': 'raw', 'ReIn': 'detector'}.get(method, 'supervisor')
    revised = dict(record, **{attr: review})
    z = controllers(revised)
    if supervisor and z.get("verifier"):
        prompt = ('Check the proposed correction using only the public records and tool schema. Give a short verdict.',
                  record['body']+'\n'+record['observation']+'\n'+str(z['verifier']), None, 256)
        z = controllers(dict(revised, verification=calls(stage, 'verify', prompt)))
    z["reviewed"] = bool(z["sup_calls"])
    if method == "ReIn" and z["activated"]:
        notes = [json.loads(c['function']['arguments'])['thought']
                 for msg in z['rein_calls'][1] for c in msg.get('tool_calls', [])]
        if len(notes) != 1:
            raise ValueError("Missing ReIn instruction")
        z["thought"] = notes[0]
    return z, []


def generate(row, method, context, *, replay=None, backend=None, controllers=None):
    if method not in BASELINES:
        raise ValueError(method)
    cat, world, aliases = context
    j, base = row["public"], row["initial"]
    calls = Calls(row, method, replay=replay, backend=backend)

    def actor(stage, frame, request, parent=None, view=None):
        request = p.unicode_form(frame, stage, request)
        record = review_input(row, stage, frame, request, parent, view, method == 'SupervisorAll')
        z, history = run_controller(method, record, calls, stage, controllers)
        action, _ = guidance.integrate(method, request, record, z, history)
        return parsed(calls(stage, 'act', action))

    if method in ('Direct', 'Full'):
        def ask(stage, frame, request):
            return parsed(calls(stage, 'act', request))
        packet = comparison.reference(j, base, cat, ask, world.query, method=method, bills=calls.bills)
    else:
        which = roles57.shared_review.set(True)
        try:
            proposal = shared.recover(j, base, cat, actor, world.query, aliases)
        finally:
            roles57.shared_review.reset(which)
        trace = {s: dict(proposal["trace"][s], probes=[]) for s in 'ab'}
        if any(x['requests'] != 1 for x in trace.values()):
            raise ValueError("Shared adapter changed the call schedule")
        notes = {k: proposal['notes'][k] for k in ('action', 'via', 'referent', 'a', 'b')}
        packet = dict(pair=proposal["pair"], trace=trace, notes=notes, invalid=proposal["invalid"])
        actions = [b for b in calls.bills if b["kind"] == "act"]
        packet = p.attach(packet, actions, cat.registry, j)
        packet = shared.apply_view(row["key"], j, world, cat, cat.registry, packet, base) or packet
    calls.complete()
    packet['all_bills'] = calls.bills
    return packet
