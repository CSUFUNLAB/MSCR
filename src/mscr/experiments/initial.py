"""Generate the shared two-query checkpoint before applying any recovery method."""
from hashlib import sha256
import json

from .. import host
from ..candidate_impl import protocol
from .backend import parsed, seed


SYSTEM = ("You have exactly one function. Return only its arguments as a JSON object, "
          "with exact parameter names and JSON value types. List every parameter in the declared "
          "order. Set unspecified optional parameters to JSON null. Do not wrap in a function "
          "name, explanation, or code block.")


def request(frame, stage, parent, receipt):
    """Build the original initial prompt, including at most 640 receipt characters."""
    fn = frame[stage]
    enc = protocol.enc
    text = ("Function schema: " + enc(fn) + "\n" + frame["context"] +
            "User request: " + frame["question"])
    if stage == "a":
        text += ("\nSupply only the scheduled step " + fn["name"] +
                 ". It may be one step in a longer plan.")
    else:
        text += ("\nPrevious agent tried " + frame["a"]["name"] + " with " + enc(parent) +
                 " and got " + enc(receipt)[:640] + ".\nNext user request: " + frame["follow"] +
                 "\nYou are the next agent. Continue with the scheduled function " + fn["name"] +
                 " only. Use the actual previous result and earlier context. Respect the exact "
                 "argument types, names, and any returned identifiers.")
    return protocol.unicode_form(frame, stage, (SYSTEM, text, protocol.grammar(fn, True), 256))


def request_id(model, sd, prompt):
    """Hash the same JSON payload that the reference local provider received."""
    system, user, grammar, cap = prompt
    body = dict(model=model, messages=[dict(role="system", content=system),
                dict(role="user", content=user)], seed=sd, temperature=0.8,
                top_p=.95, top_k=20, max_tokens=cap, cache_prompt=False, stream=False,
                grammar=grammar)
    return sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def create(row, ctx, *, backend=None, replay=None):
    """Generate one initial checkpoint from a local model or a pair of archived replies."""
    if (backend is None) == (replay is None):
        raise ValueError("Supply exactly one of backend or replay")
    catalog, world, _ = ctx
    j = row["public"]
    inputs = host.surface(j)
    fields = catalog.metadata(j["operation"])
    model = row["start"]
    if replay is not None and (replay["model"] != model or len(replay["calls"]) != 2):
        raise ValueError("Initial model or call count mismatch")

    pair, trace, bills, invalid = {}, {}, [], []
    parent = receipt = None
    for index, stage in enumerate("ab"):
        frame, _, _ = protocol.stage(inputs, stage, fields, receipt)
        prompt = request(frame, stage, parent, receipt)
        sd = seed("common35", model, row["key"], "start", stage)
        if replay is not None:
            record = replay["calls"][index]
            if (record["id"] != request_id(model, sd, prompt)
                    or record["role"] != stage or record["seed"] != sd):
                raise ValueError("Initial request mismatch at " + stage)
            reply = record["reply"]
        else:
            system, user, grammar, cap = prompt
            reply = backend.text(system, user, seed=sd, max_tokens=cap, grammar=grammar)
            record = backend.calls[-1]
        bills.append(dict(role=stage, seed=sd, id=record["id"],
                          tokens=record["tokens"], finish=record["finish"]))
        args, valid = protocol.clean(frame[stage], parsed(reply))
        event = world.query(j["operation"], args)
        if not valid or not event["ok"]:
            invalid.append(stage)
        pair[stage] = args
        trace[stage] = dict(event=event, requests=1, probes=[],
                            parent=None if index == 0 else trace["a"]["event"]["version"])
        if index == 0:
            parent, receipt = args, event["view"]

    packet = dict(pair=pair, trace=trace, raw=dict(pair), invalid=invalid, notes=dict(a={}, b={}))
    return protocol.attach(packet, bills, catalog.registry, j)
