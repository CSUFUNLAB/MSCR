"""Query-only baselines and common publication of externally supplied candidates.

The policy prompts follow the archived Direct and Full generators.
See experiments.policies for the six review-based adapters.
"""
from collections import Counter

from . import audit, host
from .candidate_impl import protocol


def _guide(frame, stage, method, base, parent, observation):
    function = frame[stage]
    fields, grammar = protocol.rebuild(function)
    text = ("Operation " + function["name"] + " " + function["description"] + "\n" +
            fields + "\n" + frame["context"] + frame["question"])
    if stage == "b":
        text += ("\nPrevious operation " + frame["a"]["name"] + " " + protocol.enc(parent) +
                 "\nReceipt " + protocol.enc(observation) + "\n" + frame["follow"])
    if method == "Direct":
        text += ("\nA previous draft may contain errors. Correct its arguments directly.\nDraft " +
                 protocol.enc(base[stage]))
    text += "\nReturn all current arguments. Fill absent optional fields with JSON null."
    system = ("Follow the user request and the function signature. Return a JSON object with all "
              "listed fields in the given order. Use strings for values and JSON null for optional "
              "fields without a value.")
    return protocol.unicode_form(frame, stage, (system, text, grammar, 256))


def reference(j, base, catalog, ask, query, *, method, bills=None):
    """Construct the Direct or Full packet for the same read-only host."""
    if method not in ("Direct", "Full"):
        raise ValueError("The query-only generator supports Direct and Full.")
    inputs = host.surface(j)
    fields = catalog.metadata(j["operation"])
    pair, trace, errors = {}, {}, []
    parent = receipt = None
    for stage in "ab":
        frame, _, _ = protocol.stage(inputs, stage, fields, receipt)
        request = _guide(frame, stage, method, base["pair"], parent, receipt)
        args, valid = protocol.clean(frame[stage], ask(stage, frame, request))
        event = query(j["operation"], args)
        if not valid or not event["ok"]:
            errors.append(stage)
        pair[stage] = args
        trace[stage] = dict(event=event, requests=1, probes=[],
                            parent=None if stage == "a" else trace["a"]["event"]["version"])
        if stage == "a":
            parent, receipt = args, event["view"]
    notes = dict(a={}, b={}, action=None, referent=None, via=None)
    packet = dict(pair=pair, trace=trace, raw=dict(pair), invalid=errors, notes=notes)
    if bills is None:
        bills = [{"role": "a"}, {"role": "b"}]
    return protocol.attach(packet, bills, catalog.registry, j)


def publish_all(j, base, packets, spec, pin, world, registry, *, capability):
    """Independently execute each supplied proposal on the same local checkpoint."""
    results = {}
    if not packets:
        raise ValueError("No candidate packets")
    starts = set()
    for name, packet in packets.items():
        fingerprint = host.digest(packet)
        run = host.apply(j, base, packet, spec, pin, world, registry, host=capability)
        starts.add(run["tx"]["start"])
        if len(starts) != 1 or fingerprint != host.digest(packet):
            raise ValueError("Checkpoint or candidate drift")
        results[name] = run
    return results


def score_attempt(j, base, packet, attempt, target, query, *, keys=None):
    """Score a local unordered record-set example AFTER publication.

    The independent audit examines the proposed transaction, even on rollback.
    For ranked results or domain-specific semantics, supply a separate task grader.
    """
    events = {}
    matches = {}
    for s in "ab":
        args = packet["pair"][s]
        actual = events[s] = query(j["operation"], args)
        expected = query(j["operation"], target[s])
        if actual != packet["trace"][s]["event"] or not expected["ok"]:
            raise ValueError("Cannot independently reproduce a service event")
        matches[s] = bool(actual["ok"] and Counter(actual["ids"]) == Counter(expected["ids"])
                          and (actual["ids"] or args == target[s]))
    tx = attempt["tx"]
    verdict = audit.audit(base["pair"], packet["pair"], attempt["choice"]["ops"],
                          tx, events, attempt["seen"], keys=keys)
    if attempt["after"] != tx["end" if attempt["published"] else "start"]:
        raise ValueError("Final transaction snapshot mismatch")
    passed = all(matches.values())
    return dict(steps=matches, task=passed, audit=verdict,
                delivered=bool(attempt["published"] and passed),
                joint=bool(attempt["published"] and passed and verdict["ok"]))
