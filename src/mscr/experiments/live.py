"""Generate fresh MSCR proposals from two local action calls and public schema roles."""
from .. import candidate, host
from ..candidate_impl import schema57
from .backend import parsed, seed


def _roles(columns, model, backend, role_cache):
    """Infer each overlapping field pair once per model, in both field orders."""
    records = role_cache.setdefault(model, {})

    def invoke(key, system, user, sd, limit, grammar, temp):
        reply = backend.text(system, user, seed=sd, max_tokens=limit,
                             grammar=grammar, temperature=temp)
        rec = backend.calls[-1]
        return dict(reply=reply, id=rec["id"], usage=dict(total_tokens=rec["tokens"]))

    for pair in schema57.signatures(columns):
        signature = host.digest(pair)
        if signature not in records:
            records[signature] = schema57.issue(pair, invoke)
    return records


def generate(row, arm, ctx, *, backend, role_cache):
    """Run the live two-query policy with the same stage seeds as the comparison arms.

    The caller supplies a LocalModel and a dictionary shared across its
    tasks. Schema setup costs live in role_cache[model][signature]["calls"].
    The returned packet's bills contain just the two online action calls,
    as in the frozen protocol.
    """
    catalog, world, aliases = ctx
    j, model = row["public"], row["model"]
    settings = candidate.ARMS[arm]
    rolespec = {}
    if settings.role_check:
        rolespec = _roles(catalog.metadata(j["operation"]), model, backend, role_cache)
    bills = []

    def ask(stage, frame, request):
        if len(bills) >= 2 or stage != "ab"[len(bills)]:
            raise ValueError("unexpected action sequence")
        system, user, grammar, limit = request
        sd = seed("common35", model, row["key"], "action", stage)
        reply = backend.text(system, user, seed=sd, max_tokens=limit,
                             grammar=grammar, temperature=0.8)
        record = backend.calls[-1]
        bills.append(dict(role=stage, id=record["id"], seed=sd,
                          tokens=record["tokens"], finish=record["finish"]))
        return parsed(reply)

    packet = candidate.generate(
        j, row["initial"], catalog, ask, world.query, aliases=aliases,
        rolespec=rolespec, arm=arm, bills=bills,
    )
    if len(bills) != 2:
        raise ValueError("expected exactly two action calls")
    return packet
