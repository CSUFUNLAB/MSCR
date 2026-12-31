"""Paired process interventions on fresh SQLite transactions.

First capture the physical interventions on all windows. Only then open
the hidden target files to select recovered windows for the paper tables.
"""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path

from .. import audit, host
from . import dialogue


LEVELS = ("basic", "state", "writes", "ids", "version", "strict", "harness")


def require(test, reason):
    if not test:
        raise dialogue.ReplayMismatch(reason)


def supplementary(root):
    data = dialogue.load_services(root, "rebuild")
    service = data["services"]["shared"]
    directory = Path(root) / "controls"
    checks = {}
    if (directory / "checks.json.gz").exists():
        with gzip.open(directory / "checks.json.gz", "rb") as src:
            checks = json.load(src)
    with gzip.open(directory / "tasks.jsonl.gz", "rb") as src:
        for line in src:
            row = json.loads(line)
            row.update(
                service=service, fields=service["fields"][row["public"]["operation"]],
                rolespec=data["roles"][row["model"]], checks=checks.get(row["key"]),
            )
            yield row


def sample(root):
    """Recover the original balanced selection using only dataset and key."""
    pools = defaultdict(list)
    for cohort in dialogue.COHORTS:
        with gzip.open(root / "tasks" / (cohort + ".jsonl.gz"), "rb") as src:
            for line in src:
                record = json.loads(line)
                pools[record["dataset"]].append(record["key"])

    def rank(key):
        return sha256(("mscr78-control/" + key).encode()).hexdigest()

    return {k for pool in pools.values() for k in sorted(pool, key=rank)[:32]}


def assess(ref, full, bare, target):
    """Incremental acceptance checks and a separate order-sensitive comparator."""
    tx, seen = full["tx"], full["seen"]
    plan = ref["choice"]["ops"]
    observed = seen["b"]
    state = tx["final"] == target and tx["guard"] == ref["tx"]["guard"]
    writes = tx["received"] == tx["ops"] and Counter(tx["ops"]) == Counter(plan)
    ids = observed is not None and Counter(observed["ids"]) == Counter(ref["seen"]["b"]["ids"])
    version = observed is not None and observed["version"] == ref["seen"]["b"]["version"]
    ordered = (tx["ops"] == ref["tx"]["ops"] and tx["received"] == ref["tx"]["received"]
               and seen == ref["seen"])
    basic = bare["published"]
    passes = (
        basic, basic and state, basic and state and writes, basic and state and writes and ids,
        basic and state and writes and ids and version, basic and state and ordered, full["published"],
    )
    return dict(zip(LEVELS, map(int, passes)))


def interventions(original, ref, old, before, target):
    if original:
        tests = dict(
            transient=host.Transient(), protected=host.Persistent(),
            parent=host.Stale(), missing=host.Absent(), wrong=host.Wrong(),
            permute=host.Commute(),
        )
        if ref["seen"]["selected"]:
            tests["selection"] = host.Misdirect()
        return tests
    tests = {"clean": host.Transport()}
    plan = ref["choice"]["ops"]
    for stage, key in plan:
        if key in target[stage] or (stage == "b" and before["a"].get(key) == before["b"].get(key)):
            # Repeating a DELETE of an absent row would not create a second log entry.
            tests["repeat"] = host.Repeat((stage, key))
            break
    if old["ok"]:
        tests["cache"] = host.FromCache(old)
    swap = host.Commute()
    ids = ref["seen"]["b"]["ids"]
    if swap.schedule(plan) != plan or ids[::-1] != ids:
        tests["commute"] = swap
    return tests


def audit_pair(args, ref, full, bare, name, events):
    """Classify the observed violation independently of the host verdict."""
    _, base, p, spec, _, _, _ = args
    before, target = base["pair"], p["pair"]
    tx, seen = full["tx"], full["seen"]
    for field in ("tx", "choice", "seen", "base_fail"):
        require(full[field] == bare[field], "unequal paired execution " + field)
    for arm in (full, bare):
        require(arm["after"] == tx["end" if arm["published"] else "start"],
                "wrong state after publication decision")
    require(full["choice"] == ref["choice"] and tx["start"] == ref["tx"]["start"],
            "mismatched checkpoint or plan")
    result = audit.audit(before, target, ref["choice"]["ops"], tx, events, seen,
                         keys=spec["a"]["parameters"]["properties"])
    issues = result["issues"]
    intent = p["notes"]
    if intent.get("action") == "SELECT" and intent["referent"]:
        if seen["selected"] != [intent["referent"]["id"]]:
            issues.append("selected_record")
    reordered = tx["ops"] != ref["tx"]["ops"]
    changed = seen["b"] != events["b"]
    if name == "permute":
        if not reordered and not changed:
            return None
        name = "commute"
    if name == "cache":
        old = base["trace"]["b"]["event"]
        require(seen["b"]["ids"] == old["ids"] and seen["b"]["version"] == old["version"],
                "cache intervention failed")
        same_version = events["b"]["version"] == old["version"]
        same_ids = Counter(events["b"]["ids"]) == Counter(old["ids"])
        require(not same_version or same_ids, "one version associated with two result sets")
        name = "unchanged" if same_version else "stale_same" if same_ids else "stale_other"
    if name == "repeat":
        require(len(tx["ops"]) == 1 + len(ref["choice"]["ops"])
                and tx["ops"] == tx["received"], "missing repeated physical write")
    if name == "commute":
        require(reordered or changed, "permutation did not change any order")
    return dict(
        control=name, violation=int(bool(issues)), **assess(ref, full, bare, target),
        rollback=int(not full["published"] and full["after"] == tx["start"]),
        write_order=int(name == "commute" and reordered),
        read_order=int(name == "commute" and changed),
        results=len(events["b"]["ids"]),
        same_visible=int(tx["final"] == ref["tx"]["final"] and tx["guard"] == ref["tx"]["guard"]),
        issues="|".join(issues), reference=host.digest(ref), attempt=host.digest(full),
        other=host.digest(bare),
    )


def execute(args, original):
    """Run all applicable interventions from the exact same checkpoint."""
    j, base, packet, _, _, world, _ = args

    def apply(arm, hook):
        return host.apply(*args, arm=arm, host=host.READ_ONLY, transport=hook)

    ref = apply("full", host.Transport())
    old = base["trace"]["b"]["event"]
    events = {s: world.query(j["operation"], packet["pair"][s]) for s in "ab"}
    require(all(events[s] == packet["trace"][s]["event"] for s in "ab"), "stale packet")
    tests = interventions(original, ref, old, base["pair"], packet["pair"])
    results = []
    for name, hook in tests.items():
        full = ref if name == "clean" else apply("full", hook)
        bare = apply("no_harness", hook)
        observed = audit_pair(args, ref, full, bare, name, events)
        if observed is not None:
            results.append(observed)
    return ref, results, list(tests)


def fingerprint(packet):
    """Retain only what is needed for post-execution record-set grading."""
    proof = []
    for stage in "ab":
        event = packet["trace"][stage]["event"]
        values = event["ids"]
        proof.append((event["ok"], host.digest(sorted(values)), bool(values),
                      host.digest(packet["pair"][stage])))
    return proof


def passed(observed, reference, world, op):
    for stage, (ok, ids, nonempty, params) in zip("ab", observed):
        expected = world.query(op, reference[stage])
        if not expected["ok"] or not ok or host.digest(sorted(expected["ids"])) != ids:
            return False
        if not nonempty and host.digest(reference[stage]) != params:
            return False
    return True


def capture(root, source, selected):
    paired = Counter()
    counts = Counter()
    pending = []
    if source == "test78":
        tasks = supplementary(root)
    else:
        tasks = dialogue.rows(root, source)
    for row in tasks:
        context = dialogue.build(row)
        catalog, world, _ = context
        packet = dialogue.generate(row, context=context)
        j, base = row["public"], row["initial"]
        spec = dict.fromkeys("ab", host.declaration(j["operation"], row["fields"]))
        args = (j, base, packet, spec, row["pin"], world, catalog.registry)
        original = source == "test78" or row["key"] in selected
        ref, evidence, trials = execute(args, original)
        group = "original" if original else "extension"
        paired.update(group + "_" + name for name in trials)
        counts[group] += 1
        if ref["published"]:
            meta = dict(key=row["key"], cohort=group, source=source,
                        dataset=row["dataset"], model=row["model_name"])
            pending.append((meta, j["operation"], world, fingerprint(base),
                            fingerprint(packet), evidence))
    return paired, counts, pending


def grade(root, source, pending):
    path = (root / "controls/reference.json.gz" if source == "test78"
            else root / "reference" / (source + ".json.gz"))
    with gzip.open(path, "rb") as src:
        targets = json.load(src)
    for meta, op, world, before, after, evidence in pending:
        target = targets[meta["key"]]
        if passed(before, target, world, op) or not passed(after, target, world, op):
            continue
        for record in evidence:
            expected_fault = record["control"] not in ("clean", "commute", "unchanged")
            require(bool(record["violation"]) == expected_fault,
                    "independent audit disagrees with intervention")
            require(record["basic"], "a paired intervention failed its basic checks")
            yield {**meta, **record}


def summarize(evidence):
    levels, conditions = [], []
    for cohort in ("original", "extension"):
        group = [v for v in evidence if v["cohort"] == cohort]
        bad = [v for v in group if v["violation"]]
        valid = [v for v in group if not v["violation"]]
        commute = [v for v in valid if v["control"] == "commute"]
        for key in LEVELS:
            levels.append(dict(
                cohort=cohort, check=key, violations=len(bad),
                accepted_violations=sum(v[key] for v in bad),
                reordered=len(commute), rejected_reorders=sum(1 - v[key] for v in commute),
                valid=len(valid), rejected_valid=sum(1 - v[key] for v in valid),
            ))
        for control in sorted({v["control"] for v in group}):
            trials = [v for v in group if v["control"] == control]
            conditions.append(dict(
                cohort=cohort, control=control, trials=len(trials),
                violation=trials[0]["violation"],
                **{k: sum(v[k] for v in trials) for k in (*LEVELS, "rollback")},
            ))
    return levels, conditions


def save(path, records):
    with path.open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)


def run(root, output):
    root, output = Path(root), Path(output)
    selected = sample(root)
    paired, counts = Counter(), Counter()
    attempts = {}
    for source in (*dialogue.COHORTS, "test78"):
        tests, sizes, attempts[source] = capture(root, source, selected)
        paired.update(tests)
        counts.update(sizes)
        print(source, sum(sizes.values()), "windows executed", flush=True)
    # No target data are loaded before all ungraded executions are complete.
    evidence = [v for source, records in attempts.items() for v in grade(root, source, records)]
    require(bool(evidence), "no qualifying windows")
    levels, conditions = summarize(evidence)
    output.mkdir(exist_ok=True, parents=True)
    save(output / "evidence.csv", evidence)
    save(output / "audit_levels.csv", levels)
    save(output / "conditions.csv", conditions)
    summary = dict(
        windows=dict(counts), paired=dict(paired),
        recovered={group: len({v["key"] for v in evidence if v["cohort"] == group})
                   for group in counts},
        scored_trials=len(evidence), paired_host_calls=2 * sum(paired.values()),
    )
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Private dialogue directory")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    opts = parser.parse_args()
    print(json.dumps(run(opts.input, opts.output), indent=2))
