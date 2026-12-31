"""Replay archived parameter submissions for the two historical appendix tables."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
import gzip
import json
from pathlib import Path

from .. import candidate, host, scope
from ..candidate_impl import protocol
from . import policies
from . import supplement_arguments as arguments
from .backend import parsed

METHODS = ("MSCR", *policies.BASELINES)
SHORT = {"SupervisorAgent": "SA-D", "SupervisorAll": "SA-A"}


class Acknowledgements:
    """A successful response records submitted parameters, without any matching objects."""

    def __init__(self, op, revision, fields):
        self.op = op
        self.revision = revision
        self.fields = fields

    def query(self, operation, args):
        if operation != self.op or not set(args) <= self.fields.keys():
            raise ValueError("unknown operation or field")
        if any(not isinstance(value, str) for value in args.values()):
            raise ValueError("expected text arguments")
        ids = [host.digest([operation, arguments.norm(args)])]
        version = host.digest([self.revision, operation, args, ids, [], True])
        return dict(ok=True, ids=ids, version=version,
                    view=dict(tool=operation, ok=True, count=1, shown=[]))


def build(row):
    op = row["public"]["operation"]
    fields = {k: dict(kind="enum" if v["values"] else "text", description=v["description"],
                      grammar="literal", ops=["equal_to"], values=v["values"])
              for k, v in row["fields"].items()}
    registry = host.Directory({op: ("__submission__", {})}, [op])
    catalog = candidate.Catalog({op: fields}, registry)
    world = Acknowledgements(op, row["revision"], fields)
    base = row["initial"]
    for stage in "ab":
        if world.query(op, base["pair"][stage]) != base["trace"][stage]["event"]:
            raise ValueError("initial acknowledgement mismatch")
    return catalog, world, {}


def generate(row, method, ctx):
    replies = row["responses"]
    if method != "MSCR":
        return policies.generate(row, method, ctx, replay=replies)
    j, base = row["public"], row["initial"]
    catalog, world, _ = ctx
    calls = policies.Calls(row, method, replay=replies)

    def ask(stage, frame, request):
        return parsed(calls(stage, "act", request))

    proposal = arguments.recover(j, base, world.fields, ask, world.query, "both")
    calls.complete()
    packet = protocol.attach(proposal, calls.bills, catalog.registry, j)
    if not arguments.validate(j, base, world.fields, packet, "both"):
        raise ValueError("unverified argument reconciliation")
    return packet


def publish(j, base, packet, ctx):
    """Enforce the historical argument and context gate, including unresolved actions."""
    catalog, world, _ = ctx
    spec = dict.fromkeys("ab", host.declaration(j["operation"], world.fields))
    before, target = base["pair"], packet["pair"]
    pin = host.revision(spec, before)
    with closing(host.workspace(spec, before, target)) as state:
        plan = scope.select(state, pin, "full")["ops"]
        state.con.execute("SAVEPOINT submit")
        host.Transport().operations(state, plan)
        actual = state.inspect()
        if actual != target or list(state.con.execute("SELECT pos,k FROM ops ORDER BY num")) != plan:
            raise ValueError("submitted arguments do not match the proposal")
        receipts = host.receipts(j, packet, catalog.registry, world.query)
        accepted = bool(receipts.allowed and not packet["invalid"] and not host.faults(spec, actual))
        if not accepted:
            state.con.execute("ROLLBACK TO submit")
        state.con.execute("RELEASE submit")
        if state.inspect() != (target if accepted else before):
            raise ValueError("transaction did not preserve its final state")
        if not accepted and state.snapshot() != state.enter:
            raise ValueError("rollback failed")
    return accepted


def execute(row, checks=None):
    ctx = build(row)
    j, base = row["public"], row["initial"]
    runs = {}
    for method in METHODS:
        packet = generate(row, method, ctx)
        accepted = publish(j, base, packet, ctx)
        bills = packet.get("all_bills", packet["bills"])
        tokens = sum(b["tokens"] for b in bills)
        fingerprint = host.digest([packet["pair"], packet["invalid"], accepted, len(bills), tokens])
        if checks is not None and fingerprint != checks[method]:
            raise ValueError(f"frozen parameter attempt mismatch for {method}")
        runs[method] = dict(pair=packet["pair"], accepted=accepted, calls=len(bills), tokens=tokens)
    return row["key"], row["dataset"], base["pair"], runs


def match(pair, target):
    return all(arguments.norm(pair[stage]) == target[stage] for stage in "ab")


def score(before, run, target):
    initial = match(before, target)
    delivered = run["accepted"]
    passed = delivered and match(run["pair"], target)
    return dict(windows=1, failed=int(not initial), fix=int(not initial and passed),
                harm=int(initial and delivered and not passed), rollback=int(initial and not delivered),
                passed=int(passed), tokens=run["tokens"])


def _write(path, rows):
    with path.open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run(root, output):
    root, output = Path(root), Path(output)
    checks = None
    if (root / "parameter_checks.json.gz").is_file():
        with gzip.open(root / "parameter_checks.json.gz", "rb") as stream:
            checks = json.load(stream)
    attempts = []
    with gzip.open(root / "parameters.jsonl.gz", "rb") as stream:
        for line in stream:
            row = json.loads(line)
            expected = checks[row["key"]] if checks is not None else None
            attempts.append(execute(row, expected))
    # Open held-back reference arguments only after generating and publishing all arms.
    with gzip.open(root / "parameter_reference.json.gz", "rb") as stream:
        labels = json.load(stream)
    by_method, by_dataset = defaultdict(Counter), defaultdict(Counter)
    records = []
    for key, source, before, runs in attempts:
        target = labels.pop(key)
        for method, result in runs.items():
            metrics = score(before, result, target)
            by_method[method].update(metrics)
            if method == "MSCR":
                by_dataset[source].update(metrics)
            records.append(dict(key=key, dataset=source, method=method, **metrics, calls=result["calls"]))
    if not attempts or labels:
        raise ValueError("incomplete parameter replay")
    output.mkdir(exist_ok=True, parents=True)
    _write(output / "parameter.csv", [
        dict(method=SHORT.get(k, k), **by_method[k]) for k in METHODS
    ])
    _write(output / "parameter_sources.csv", [
        dict(dataset=k, **{name: v for name, v in counts.items() if name != "tokens"})
        for k, counts in sorted(by_dataset.items(), key=lambda x: -x[1]["windows"])
    ])
    _write(output / "parameter_trials.csv", records)
    return dict(windows=len(attempts), attempts=len(records), checked=checks is not None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, required=True, help="Private supplement directory")
    cli.add_argument("--output", type=Path, required=True, help="Generated tables")
    options = cli.parse_args()
    print(json.dumps(run(options.input, options.output)))
