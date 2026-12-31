"""Replay the first TeamBench file batch and the five-draw follow-up, fully offline."""
import argparse
from collections import Counter
from dataclasses import replace
from itertools import combinations
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..search_core.anchor import acquire_sufficient_anchor
from ..search_core.contracts import passed, rejected
from ..search_core.contraction import contract_sufficient_anchor
from ..search_core.envelope import EnvelopeConstructionKind, RecoveryEnvelope, RecoveryEnvelopeLadder
from . import teambench_roles as roles
from .retrieval_io import read_private, require, write_table

UNITS = ("a", "b", "memo")
ORDER = ("memo", "a", "b")
OUTPUTS = ("proposal", "review", "answer.json", "attestation.json", "lineage")


def seed(*parts):
    return 10000 + int(roles.identity(parts)[:10], 16) % 1800000000


def select(checkpoint, evaluate):
    """The original v1 broad anchor and restart-after-deletion search."""
    history = []

    def probe(scope):
        accepted, tokens = evaluate(scope, len(history))
        history.append((scope, accepted, tokens))
        return replace((passed if accepted else rejected)(scope), provider_calls=3,
                       candidate_cost=tokens, evidence=dict(checkpoint=checkpoint, trial=len(history)-1))

    ladder = RecoveryEnvelopeLadder((RecoveryEnvelope(
        "ALL", 0, UNITS, EnvelopeConstructionKind.BROAD_RECOVERABLE,
        {"coverage": "semantic_consumption_incomplete"}, {"parent": checkpoint}),))
    anchor = acquire_sufficient_anchor(ladder, probe)
    if not anchor.anchor_scope:
        require(len(history) == 1 and history[0][1] is False, "invalid TeamBench anchor evaluation")
        return None, history
    result = contract_sufficient_anchor(anchor, probe, ORDER, budget=5)
    require(result.certificate.issued and len(history) <= 6, "invalid TeamBench certificate")
    return result.selected_scope, history


def answer(record, model, role, prompt, value, limit, grammar=None):
    request = dict(model=model, messages=[dict(role="system", content=role),
                                          dict(role="user", content=prompt)],
                   temperature=.8, top_p=.95, top_k=20, seed=value, max_tokens=limit,
                   cache_prompt=False, stream=False)
    if grammar:
        request["grammar"] = grammar
    require(roles.identity(request) == record["request"], "TeamBench role request mismatch")
    return record["reply"]


def _prepare(row, base):
    key = row["case"]
    repeat = row["mode"] == "repeat"
    family, number = key.split("_")
    start = ((3000000 if family == "IR1" else 5000000) + int(number)*1000
             if repeat else seed(key, "lead"))
    info = row["info"]
    versions = []
    for n, contents in enumerate(roles.inputs(info, row["fault"])):
        path = base / ("fault" if n else "clean")
        path.mkdir()
        text = answer(row["memo"][n], row["model"],
                      "You prepare a provisional lead for an evidence review.",
                      info["question"] + "\n" + contents["a"] +
                      "\nWrite only a tentative answer value, preserving units and punctuation.",
                      start, 36)
        files = dict(public=info, cursor="executor", annotation=row["annotations"][n],
                     memo=roles.fact(text), **contents)
        for k, value in files.items():
            roles.write(path / k, value)
        versions.append(roles.identity(files))
    return start, versions


def _branch(row, base, tag, scope, start, clean):
    """Resume from real files in a private branch. Each write is followed by readback."""
    parent, donor = base / ("clean" if clean else "fault"), base / "clean"
    before, source = roles.tree(parent), roles.tree(donor)
    require(len(set(scope)) == len(scope) and set(scope) <= set(UNITS))
    work = base / tag
    work.mkdir()
    for name in before:
        (work / name).write_bytes((parent / name).read_bytes())
    require(roles.tree(work) == before and roles.read(work / "cursor") == "executor")
    writes = []
    for name in scope:
        blob = (donor / name).read_bytes()
        count = (work / name).write_bytes(blob)
        require(count == len(blob) and roles.sha(work / name) == source[name])
        writes.append(name)
    boundary = roles.tree(work)
    observed = []
    calls = row["calls"][tag]
    require(len(calls) == 3)
    for j, (role, prompt, limit, output) in enumerate(roles.prompts(work)):
        fmt = roles.grammar(role, prompt) if row["mode"] == "batch" else None
        result = answer(calls[j], row["model"], role, prompt, start+j, limit, fmt)
        roles.write(work / output, roles.convert(result))
        observed.append(output)
    roles.write(work / "attestation.json", roles.signed(work))
    observed.append("attestation.json")
    roles.write(work / "lineage", roles.lineage(work))
    observed.append("lineage")
    after = roles.tree(work)
    parts = roles.checks(work)
    receipt = writes == list(scope) and all(boundary[k] == source[k] for k in writes)
    keep = (before == roles.tree(parent) and source == roles.tree(donor)
            and all(before[k] == boundary[k] == after[k] for k in before.keys() - set(scope)))
    state = (all(parts.values()) and tuple(observed) == OUTPUTS and set(after) == set(before) | set(OUTPUTS)
             and all(after[k] == boundary[k] for k in before))
    data = dict(scope=scope, seed=start, before=before, source=source, boundary=boundary,
                after=after, direct=writes, parts=parts, R=receipt, K=keep, S=state)
    require(receipt and keep, "unexpected file change")
    return dict(seal=roles.identity(data), S=state, answer=roles.read(work / "answer.json"),
                attestation=roles.read(work / "attestation.json"), records=[after[k] for k in OUTPUTS],
                writes=len(writes), changed=sum(before[k] != boundary[k] for k in writes),
                tokens=sum(c["tokens"] for c in calls))


def _execute(row, base):
    """Run the search and all applicable arms without terminal grading inputs."""
    start, versions = _prepare(row, base)
    key, repeated = row["case"], row["mode"] == "repeat"
    trials = {}

    def run(kind, scope=(), clean=False):
        if repeated:
            tag = kind
            offset = 5 if kind.endswith("_run") else (
                30 + 5 * int(kind[1:]) if kind.startswith("p") else 100 + 5 * int(kind[-1]))
            value = start + offset
        else:
            tag = ("clean" if clean else "base") + "_" + kind + "_" + ("".join(scope) or "zero")
            value = seed("study300", key, kind, scope if kind == "probe" else "common")
        if tag not in trials:
            trials[tag] = _branch(row, base, tag, scope, value, clean)
        return tag

    good = run("clean_run" if repeated else "initial", clean=True)
    bad = run("fault_run" if repeated else "initial")

    def evaluate(scope, i):
        result = trials[run(f"p{i}" if repeated else "probe", scope)]
        return result["S"], result["tokens"]

    selected, probes = select(roles.identity(roles.tree(base / "fault")), evaluate)
    arms = {}
    if repeated:
        require(selected is not None)
        cache = {}
        for name, scope, count in (("d", selected, 5), ("full", UNITS, 5), ("none", (), 5),
                                   ("fixed", ("a",), 1)):
            arms[name] = []
            for j in range(count):
                if (scope, j) not in cache:
                    cache[scope, j] = run(name+str(j), scope)
                arms[name].append(cache[scope, j])
    else:
        # Historical file adapter's Direct arm uses public, template-specific evidence checks.
        def feasible(scope):
            values = [roles.read(base / ("clean" if k in scope else "fault") / k) for k in ("a", "b")]
            return roles.possible(row["info"], *values)

        choices = (x for n in (1, 2, 3) for x in combinations(UNITS, n))
        direct = next((x for x in choices if feasible(x)), UNITS)
        arms = dict(Direct=[run("d0", direct)], Full=[run("d0", UNITS)],
                    MSCR=[run("d0", selected)] if selected else [])
    return dict(good=good, bad=bad, selected=list(selected or ()), trials=trials,
                versions=versions, arms=arms, probes=probes)


def _score(row, result, reference):
    require(result["versions"] == reference["versions"] and result["selected"] == reference["selected"])
    trials = result["trials"]
    require(trials.keys() == reference["branches"].keys())
    for tag, trial in trials.items():
        archived = reference["branches"][tag]
        require(trial["seal"] == archived["seal"], "file versions or execution log mismatch")
        _, correct = roles.grade(trial["answer"], trial["attestation"], row["info"]["docs"],
                                 reference["expected"])
        require(correct == archived["official"], "terminal grade differs from stock TeamBench")
        trial.update(T=correct, J=correct and trial["S"])
    eligible = trials[result["good"]]["J"] and not trials[result["bad"]]["J"]
    if row["mode"] == "repeat":
        require(eligible)
    records = []
    for name, tags in result["arms"].items():
        draws = [trials[t] for t in tags]
        first = draws[0] if draws else {}
        probes = result["probes"] if name in ("MSCR", "d") else []
        paired = 0
        if row["mode"] == "repeat" and name in ("d", "full"):
            paired = sum(not trials[a]["J"] and not trials[b]["J"]
                         for a, b in zip(result["arms"]["d"], result["arms"]["full"], strict=True))
        records.append(dict(method={"d": "MSCR", "full": "Full", "none": "NoRepair",
                                    "fixed": "RestoreA"}.get(name, name),
                            template=row["case"].split("_")[0], model=row["model"],
                            eligible=int(eligible), initial_T=int(trials[result["bad"]]["T"]),
                            probes=len(probes), writes=first.get("writes", 0),
                            changed=first.get("changed", 0), joint=int(first.get("J", 0)),
                            tokens=first.get("tokens", 0)+sum(p[2] for p in probes),
                            draws=len(tags), answers=sum(x["T"] for x in draws),
                            joint_draws=sum(x["J"] for x in draws),
                            unapplied=int(not draws), any_failure=int(any(not x["J"] for x in draws)),
                            shared_failures=paired, repeated=int(len(draws) > 1),
                            stable=int(len(draws) > 1 and len({tuple(x["records"]) for x in draws}) == 1)))
    return records


def replay(root, output=None):
    """Rebuild from archived requests and responses. No inference or network access."""
    require(__debug__, "run without optimization to retain original file contract assertions")
    inputs = read_private(root, "files")
    require(len(inputs) == 236)
    generated = []
    for row in inputs:
        with TemporaryDirectory(prefix="mscr-files-") as temp:
            generated.append(_execute(row, Path(temp)))
    references = read_private(root, "grades")
    groups = {}
    for row, decisions, gold in zip(inputs, generated, references, strict=True):
        for record in _score(row, decisions, gold):
            for template in (record["template"], "All"):
                key = (row["mode"], record["model"], template, record["method"])
                totals = groups.setdefault(key, Counter())
                totals["attempted"] += 1
                if record["eligible"]:
                    totals.update({k: v for k, v in record.items() if isinstance(v, int)})
    totals = [dict(cohort=c, model=m, template=t, method=a, **s)
              for (c, m, t, a), s in groups.items()]
    write_table(output, "teambench.csv", totals)
    return totals


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("root", type=Path)
    args.add_argument("--output", type=Path)
    params = args.parse_args()
    print(json.dumps(replay(params.root, params.output), indent=2))
