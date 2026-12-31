"""Run the historical TeamBench v1 file protocol with fresh loopback inference."""
import argparse
from collections import Counter
from itertools import combinations
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .backend import LocalModel
from .retrieval_io import read_private, require, write_table
from .teambench import UNITS, OUTPUTS, seed, select
from . import teambench_roles as roles


def fresh_folder(folder):
    folder = Path(folder).resolve()
    require(not folder.is_relative_to(Path(__file__).resolve().parents[3]),
            "Use a separate private directory outside the checkout")
    folder.mkdir(exist_ok=True, parents=True)
    require(not any(folder.iterdir()), "Choose an empty destination")
    return folder


def prepare(archive, folder):
    """Strip historical continuations and branch verdicts before fresh inference."""
    folder = fresh_folder(folder)
    rows = read_private(archive, "files")
    grades = read_private(archive, "grades")
    cases, goals = [], []
    for row, grade in zip(rows, grades, strict=True):
        case = {key: row[key] for key in ("annotations", "case", "fault", "info", "mode", "model")}
        roles.inputs(case["info"], case["fault"])
        cases.append(case)
        goals.append(dict(case=roles.identity(case), expected=grade["expected"]))
    roles.write(folder / "cases.json", cases)
    roles.write(folder / "goals.json", goals)
    return len(cases)


def checkpoints(case, root, model):
    template, index = case["case"].split("_")
    start = seed(case["case"], "lead")
    if case["mode"] == "repeat":
        start = (3000000 if template == "IR1" else 5000000) + int(index) * 1000
    info = case["info"]
    for i, documents in enumerate(roles.inputs(info, case["fault"])):
        path = root / ("fault" if i else "clean")
        path.mkdir()
        text = model.text("You prepare a provisional lead for an evidence review.",
                          info["question"] + "\n" + documents["a"] +
                          "\nWrite only a tentative answer value, preserving units and punctuation.",
                          seed=start, max_tokens=36)
        files = dict(public=info, cursor="executor", annotation=case["annotations"][i],
                     memo=roles.fact(text), **documents)
        for name, content in files.items():
            roles.write(path / name, content)
    return start


def branch(root, tag, scope, start, model, *, clean=False, batch=False):
    """Read and write files on an isolated branch, consuming newly generated records."""
    source = root / "clean"
    parent = source if clean else root / "fault"
    work = root / tag
    work.mkdir()
    before, donor = roles.tree(parent), roles.tree(source)
    require(len(set(scope)) == len(scope) and set(scope) <= set(UNITS), "Invalid restore set")
    for name in before:
        (work / name).write_bytes((parent / name).read_bytes())
    require(roles.tree(work) == before and roles.read(work / "cursor") == "executor")
    writes = []
    for name in scope:
        data = (source / name).read_bytes()
        require((work / name).write_bytes(data) == len(data) and roles.sha(work / name) == donor[name])
        writes.append(name)
    boundary = roles.tree(work)
    produced = []
    offset = len(model.calls)
    for j, (role, prompt, cap, output) in enumerate(roles.prompts(work)):
        grammar = roles.grammar(role, prompt) if batch else None
        reply = model.text(role, prompt, seed=start+j, max_tokens=cap, grammar=grammar)
        roles.write(work / output, roles.convert(reply))
        produced.append(output)
    roles.write(work / "attestation.json", roles.signed(work))
    roles.write(work / "lineage", roles.lineage(work))
    produced.extend(("attestation.json", "lineage"))
    after = roles.tree(work)
    parts = roles.checks(work)
    receipt = writes == list(scope) and all(boundary[k] == donor[k] for k in writes)
    keep = (before == roles.tree(parent) and donor == roles.tree(source)
            and all(before[k] == boundary[k] == after[k] for k in before.keys() - set(scope)))
    state = (all(parts.values()) and tuple(produced) == OUTPUTS
             and set(after) == set(before) | set(OUTPUTS) and all(after[k] == boundary[k] for k in before))
    require(receipt and keep, "Unexpected file change")
    seal = roles.identity(dict(scope=scope, seed=start, before=before, source=donor,
                               boundary=boundary, after=after, direct=writes, parts=parts,
                               R=receipt, K=keep, S=state))
    calls = model.calls[offset:]
    require(len(calls) == 3, "Expected three role calls")
    return dict(seal=seal, S=state, answer=roles.read(work / "answer.json"),
                attestation=roles.read(work / "attestation.json"), records=[after[k] for k in OUTPUTS],
                writes=len(writes), changed=sum(before[k] != boundary[k] for k in writes),
                tokens=sum(c["tokens"] for c in calls))


def execute(case, root, model):
    """Search only with execution evidence. No reference labels are available here."""
    key, repeat = case["case"], case["mode"] == "repeat"
    start = checkpoints(case, root, model)
    trials = {}

    def run(kind, scope=(), clean=False):
        if repeat:
            tag = kind
            if kind.endswith("_run"):
                value = start + 5
            elif kind.startswith("p"):
                value = start + 30 + 5 * int(kind[1:])
            else:
                value = start + 100 + 5 * int(kind[-1])
        else:
            tag = ("clean" if clean else "base") + "_" + kind + "_" + ("".join(scope) or "zero")
            value = seed("study300", key, kind, scope if kind == "probe" else "common")
        if tag not in trials:
            trials[tag] = branch(root, tag, scope, value, model, clean=clean, batch=not repeat)
        return tag

    good = run("clean_run" if repeat else "initial", clean=True)
    bad = run("fault_run" if repeat else "initial")

    def evaluate(scope, i):
        trial = trials[run(f"p{i}" if repeat else "probe", scope)]
        return trial["S"], trial["tokens"]

    selected, probes = select(roles.identity(roles.tree(root / "fault")), evaluate)
    if repeat:
        arms, cache = {}, {}
        for name, scope, count in (("MSCR", selected, 5), ("Full", UNITS, 5),
                                   ("NoRepair", (), 5), ("RestoreA", ("a",), 1)):
            arms[name] = []
            if scope is None:
                continue
            for j in range(count):
                if (scope, j) not in cache:
                    cache[scope, j] = run(name + str(j), scope)
                arms[name].append(cache[scope, j])
    else:
        def feasible(scope):
            current = [roles.read(root / ("clean" if k in scope else "fault") / k) for k in "ab"]
            return roles.possible(case["info"], *current)

        choices = (scope for size in (1, 2, 3) for scope in combinations(UNITS, size))
        direct = next((scope for scope in choices if feasible(scope)), UNITS)
        arms = dict(Direct=[run("d0", direct)], Full=[run("d0", UNITS)],
                    MSCR=[run("d0", selected)] if selected else [])
    return dict(case=roles.identity(case), selected=selected, probes=probes,
                good=good, bad=bad, arms=arms, trials=trials)


def score(case, result, goal):
    require(roles.identity(case) == result["case"] == goal["case"], "Wrong grading target")
    trials = result["trials"]
    correctness = {}
    for key, trial in trials.items():
        _, passed = roles.grade(trial["answer"], trial["attestation"],
                                case["info"]["docs"], goal["expected"])
        correctness[key] = (passed, passed and trial["S"])
    eligible = correctness[result["good"]][1] and not correctness[result["bad"]][1]
    for method, tags in result["arms"].items():
        probes = result["probes"] if method == "MSCR" else []
        first = trials[tags[0]] if tags else {}
        yield dict(case=case["case"], template=case["case"].split("_")[0], method=method,
                   eligible=int(eligible), clean=int(correctness[result["good"]][1]),
                   injected=int(correctness[result["bad"]][1]), unapplied=int(not tags),
                   probes=len(probes), writes=first.get("writes", 0), changed=first.get("changed", 0),
                   joint=int(bool(tags) and correctness[tags[0]][1]),
                   tokens=first.get("tokens", 0) + sum(p[2] for p in probes),
                   draws=len(tags), answers=sum(correctness[k][0] for k in tags),
                   joint_draws=sum(correctness[k][1] for k in tags))


def run(inputs, output, model, cohort, slot, limit=None):
    require(__debug__, "Run without Python optimization")
    require(limit is None or limit > 0, "Limit must be positive")
    cases = roles.read(inputs / "cases.json")
    positions = [i for i, case in enumerate(cases)
                 if case["mode"] == cohort and case["model"] == slot][:limit]
    require(positions, "No cases in this cohort and model slot")
    output = fresh_folder(output)
    for i in positions:
        offset = len(model.calls)
        with TemporaryDirectory(prefix="mscr-files-live-") as temp:
            result = execute(cases[i], Path(temp), model)
        result["requests"] = [{k: v for k, v in call.items() if k != "reply"}
                              for call in model.calls[offset:]]
        roles.write(output / f"{i}.json", result)
    # Isolate grading until all continuation and selection decisions are complete.
    goals = roles.read(inputs / "goals.json")
    rows = [row for i in positions
            for row in score(cases[i], roles.read(output / f"{i}.json"), goals[i])]
    write_table(output, "cases.csv", rows)
    groups = {}
    for row in rows:
        counters = groups.setdefault(row["method"], Counter())
        counters["attempted"] += 1
        for k, v in row.items():
            if isinstance(v, int):
                counters[k] += v if row["eligible"] or k in ("clean", "injected") else 0
    summary = [dict(cohort=cohort, slot=slot, model=model.model, method=name, **counts)
               for name, counts in groups.items()]
    write_table(output, "teambench_live.csv", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    extract = actions.add_parser("prepare")
    extract.add_argument("archive", type=Path)
    extract.add_argument("folder", type=Path)
    fresh = actions.add_parser("run")
    fresh.add_argument("inputs", type=Path)
    fresh.add_argument("--cohort", required=True, choices=["batch", "repeat"])
    fresh.add_argument("--slot", required=True, choices=["qwen", "phi", "qwen-local"])
    fresh.add_argument("--model", required=True)
    fresh.add_argument("--url", required=True)
    fresh.add_argument("--output", required=True, type=Path)
    fresh.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.action == "prepare":
        print(prepare(args.archive, args.folder), "input cases prepared")
    else:
        model = LocalModel(args.url, args.model)
        print(json.dumps(run(args.inputs, args.output, model, args.cohort, args.slot, args.limit),
                         indent=2))


if __name__ == "__main__":
    main()
