from copy import deepcopy
from dataclasses import dataclass

from . import host
from importlib.util import find_spec

READY = find_spec(__package__ + '.candidate_impl') is not None
if READY:
    from .candidate_impl import (admission, consumer58, intent63, mscr57, protocol,
                                 resume60, roles57, schema57, view57)
    roles57.enable()


@dataclass(frozen=True)
class Policy:
    refine: bool = True
    role_check: bool = True
    guard: bool = True


ARMS = {
    "MSCR": Policy(),
    "no_AB_refine": Policy(refine=False),
    "no_role": Policy(role_check=False),
    "no_refine_role": Policy(refine=False, role_check=False),
    "no_AB_guard": Policy(guard=False),
}


class Catalog:

    def __init__(self, fields, registry, *, labels=None, shared=None):
        self.fields = deepcopy(fields)
        self.registry = registry
        self.shared = shared or {}
        self.labels = labels if labels is not None else {
            op: op.split("_")[0].removesuffix("s") if "_" in op else op
            for op in fields
        }
        for op, columns in self.fields.items():
            identity = registry.display[op][0]
            for name, column in columns.items():
                column.setdefault("identity", name == identity)
                column.setdefault("spatial", False)

    def metadata(self, name):
        return self.fields[name]


def classify_roles(fields, call):
    if not READY:
        raise ImportError("Run prepare.py first")
    return {
        host.digest(pair): schema57.issue(pair, call)
        for pair in schema57.signatures(fields)
    }


def checkpoint(j, pair, registry, query):
    op = j["operation"]
    events = {stage: query(op, pair[stage]) for stage in "ab"}
    version = events["a"]["version"]
    trace = {
        stage: {
            "event": event,
            "parent": version if stage == "b" else None,
            "requests": 1,
            "probes": [{"args": dict(pair[stage]), "version": event["version"]}],
        }
        for stage, event in events.items()
    }
    return {
        "pair": deepcopy(pair),
        "trace": trace,
        "invalid": [stage for stage in "ab" if not events[stage]["ok"]],
        "binding": registry.capture(j, events["a"]),
        "visible": True,
    }


def _preflight(j, base, packet, catalog, query, rolespec):
    if packet["invalid"] != ["b"]:
        return packet
    registry = catalog.registry
    check = host.receipts(j, packet, registry, query)
    if check.state != "review" or list(check.missing) != ["unresolved_action:b"]:
        return packet
    plan = admission.derive(j, base, packet, catalog)
    if not plan:
        return packet
    fresh = admission.materialize(j, base, packet, plan, query)
    if fresh is None:
        return packet
    fields = catalog.metadata(j["operation"])
    if not resume60.current(fields, j, base, fresh, registry):
        return packet
    for p in (packet, fresh):
        if not consumer58.validate(p, j, rolespec) or not view57.verify(j, p, fields, registry):
            return packet
    if plan != admission.derive(j, base, packet, catalog):
        return packet
    if fresh != admission.materialize(j, base, packet, plan, query):
        return packet
    if not host.receipts(j, fresh, registry, query).allowed:
        return packet
    return fresh


def generate(j, base, catalog, ask, query, *, aliases=None, rolespec=None,
             arm="MSCR", bills=None):
    if not READY:
        raise ImportError('Install pinned candidate adapters with prepare.py')
    policy = ARMS[arm]
    fields = catalog.metadata(j["operation"])

    def model(stage, frame, request):
        return ask(stage, frame, protocol.unicode_form(frame, stage, request))

    raw = mscr57.recover(
        j, base, catalog, model, query, aliases or {},
        rolespec=rolespec, refine=policy.refine,
        role_check=policy.role_check, guard=policy.guard,
    )
    raw = consumer58.apply(raw, j, fields, query, rolespec)
    if bills is None:
        bills = [{"role": "a"}, {"role": "b"}]
    before = protocol.attach(raw, bills, catalog.registry, j)
    packet = resume60.apply(j, base, before, catalog, query)
    plan, _ = intent63.narrow(j, base, packet, catalog)
    if plan:
        if plan["intent"] == "CHOOSE":
            return packet
        packet = intent63.g.apply(j, base, packet, catalog, query, plan, None)
    if packet["invalid"]:
        return _preflight(j, base, packet, catalog, query, rolespec)
    return packet
