"""Reconstruct a two-read experiment from a frozen checkpoint and raw replies.

No model, billing provider, private scorer or historical source tree is loaded.
"""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path

from .. import candidate, host
from .dialogue_service import World


COHORTS = ("held", "hist", "rebuild", "extra")


class ReplayMismatch(ValueError):
    """The frozen inputs and the current execution disagree."""


class _Snapshot(dict):
    bound = None


def load_services(root, cohort):
    if cohort not in COHORTS:
        raise ValueError("unknown cohort")
    with gzip.open(Path(root) / "services" / (cohort + ".json.gz"), "rb") as src:
        data = json.load(src)
    data["services"] = {k: _Snapshot(v) for k, v in data["services"].items()}
    return data


def context(service):
    """Build a catalog and a provider from projected database rows."""
    if isinstance(service, _Snapshot) and service.bound is not None:
        return service.bound
    world = World(service)
    registry = host.Directory(service["display"], service["fields"])
    catalog = candidate.Catalog(service["fields"], registry,
                                labels=service["labels"], shared=service["shared"])
    result = (catalog, world, world.mapping)
    if isinstance(service, _Snapshot):
        service.bound = result
    return result


def rows(root, cohort=None):
    """Yield experiment inputs in archive order, with no task labels."""
    root = Path(root)
    for name in COHORTS if cohort is None else (cohort,):
        data = load_services(root, name)
        check_file = root / "checks" / (name + ".json.gz")
        checks = None
        if check_file.exists():
            with gzip.open(check_file, "rb") as handle:
                checks = json.load(handle)
        with gzip.open(root / "tasks" / (name + ".jsonl.gz"), "rb") as handle:
            for line in handle:
                row = json.loads(line)
                if row["cohort"] != name:
                    raise ReplayMismatch("cohort mismatch")
                service = data["services"][row["service_id"]]
                row.update(
                    service=service, fields=service["fields"][row["public"]["operation"]],
                    labels=service["labels"], shared=service["shared"], aliases=service["aliases"],
                    rolespec=data["roles"][row["model"]], checks=checks.pop(row["key"]) if checks is not None else None,
                )
                yield row
        if checks:
            raise ReplayMismatch("missing archived windows")


def build(row):
    """Return the execution context after checking both saved reads."""
    catalog, world, aliases = context(row["service"])
    op = row["public"]["operation"]
    base = row["initial"]
    declaration = host.declaration(op, row["fields"])
    if host.revision(dict.fromkeys("ab", declaration), base["pair"]) != row["pin"]:
        raise ReplayMismatch("checkpoint pin mismatch")
    for stage in "ab":
        if world.query(op, base["pair"][stage]) != base["trace"][stage]["event"]:
            raise ReplayMismatch("checkpoint service mismatch at " + stage)
    return catalog, world, aliases


def generate(row, arm="MSCR", *, context=None):
    """Reissue both prompts, consume the corresponding saved replies and run probes."""
    catalog, world, aliases = context if context is not None else build(row)
    bills = []
    calls = row["arms"][arm]

    def ask(stage, frame, request):
        if len(bills) >= 2 or stage != "ab"[len(bills)]:
            raise ReplayMismatch("unexpected model call")
        rid = calls[len(bills)]
        record = row["requests"][rid]
        if host.digest(request) != record["prompt"]:
            raise ReplayMismatch(f"{arm} prompt mismatch at {stage}")
        config = record["settings"]
        if config["model"] != row["model"]:
            raise ReplayMismatch("wrong model")
        bills.append(dict(role=stage, seed=config["seed"], id=rid,
                          tokens=record["tokens"], finish=record["finish"]))
        try:
            value = json.loads(record["reply"].strip())
            host.digest(value)
            return value
        except (ValueError, UnicodeError):
            return None

    packet = candidate.generate(
        row["public"], row["initial"], catalog, ask, world.query,
        aliases=aliases, rolespec=row["rolespec"], arm=arm, bills=bills,
    )
    if len(bills) != 2 or (row.get("checks") is not None and host.digest(packet) != row["checks"][arm]):
        raise ReplayMismatch(f"{arm} candidate packet mismatch")
    return packet


def verify(root, cohort=None):
    """Check all saved reads, regenerated prompts and candidate packets."""
    summary = Counter()
    for item in rows(root, cohort):
        ctx = build(item)
        if item["arms"].keys() != candidate.ARMS.keys():
            raise ReplayMismatch("candidate policies do not match the frozen design")
        for arm in candidate.ARMS:
            generate(item, arm, context=ctx)
            summary["packets"] += 1
        summary["windows"] += 1
    if not summary:
        raise ReplayMismatch("no windows found")
    return dict(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--cohort", choices=COHORTS)
    args = parser.parse_args()
    print(json.dumps(verify(args.root, args.cohort)))
