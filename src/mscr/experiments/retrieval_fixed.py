"""Table 28. Replay all nine fixed-evidence policies and evaluate readback separately."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import statistics

from .retrieval_agent import TABLE
from .retrieval_fixed_policy import start, propose, commit, value
from .retrieval_io import Roles, h, read_private, require, sig, write_table
from .retrieval_open import _full, _official_score


def run_case(task, roles, methods=TABLE):
    """Generate the initial state and recover from that same state with each policy."""
    require(__debug__, "enable the original transaction assertions by running without -O")
    require(set(methods) <= set(TABLE) and len(set(methods)) == len(methods))
    base = start(task, roles)
    result = {"Initial": base}
    for method in methods:
        action = propose(task, method, base, roles)
        proof = commit(method, base, action["target"])
        require(proof["receipt"]["start"] == base["start"] and proof["receipt"]["committed"])
        require(proof["receipt"]["final"] == action["target"])
        if action["consumer"] and action["reason"] in ("regenerate", "resume_consumer"):
            require(action["consumer"]["read"] == sig(action["target"]["a"]))
        result[method] = dict(proposal=action, commit=proof)
    return result


def _score(dataset, answer, gold):
    if dataset == "GSM-Plus":
        require(value(gold) is not None, "invalid GSM-Plus label")
        return float(bool(answer.strip()) and value(answer) == value(gold))
    return _official_score(dataset, answer, gold)


def replay(root, output=None, *, official=False):
    """Load labels only after the full set of model responses has been replayed."""
    cases = read_private(root, "tasks")
    require(len(cases) == 119)
    cache = read_private(root, "responses")
    computed = {key: run_case(task, Roles(66, cache=cache)) for key, task in cases.items()}
    labels = read_private(root, "grades")
    gold = read_private(root, "references") if official else {}
    groups = defaultdict(list)
    for key, procedures in computed.items():
        dataset = labels[key]["dataset"]
        for method, record in procedures.items():
            row = labels[key]["records"][method]
            require(sig(record) == row["seal"], "fixed-evidence branch mismatch")
            if method == "Initial":
                state, calls, writes = record["state"], record["calls"], 0
            else:
                receipt = record["commit"]["receipt"]
                state, calls, writes = receipt["final"], record["proposal"]["calls"], len(receipt["received"])
            answer = state["b"]["answer"]
            require(h(answer) == row["prediction"], "answer differs from archived output")
            score = _score(dataset, answer, gold[key]) if official else row["score"]
            require(abs(score - row["score"]) <= 1e-12, "score differs from archived evaluation")
            ok = _full(score)
            if method == "Initial":
                correct = ok
            groups[dataset, method].append(dict(initial=correct, ok=ok, score=score, writes=writes,
                                                calls=len(calls), tokens=sum(x["total_tokens"] for x in calls)))
    totals = []
    for dataset in ("GAIA", "AssistantBench", "GSM-Plus"):
        for method in ("Initial", *TABLE):
            data = groups[dataset, method]
            n = len(data)
            right = sum(r["initial"] for r in data)
            full = sum(r["ok"] for r in data)
            fixed = sum(r["ok"] and not r["initial"] for r in data)
            harmed = sum(r["initial"] and not r["ok"] for r in data)
            require(right+fixed-harmed == full)
            totals.append(dict(dataset=dataset, method=method, n=n, wrong0=n-right, right0=right,
                               repaired=fixed, harmed=harmed, full=full,
                               mean_score=round(statistics.mean(r["score"] for r in data), 7),
                               avg_commit_writes=round(statistics.mean(r["writes"] for r in data), 4),
                               avg_calls=round(statistics.mean(r["calls"] for r in data), 4),
                               avg_tokens=round(statistics.mean(r["tokens"] for r in data), 4)))
    write_table(output, "fixed_summary.csv", totals)
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--official", action="store_true")
    args = parser.parse_args()
    print(json.dumps(replay(args.root, args.output, official=args.official), indent=2))
