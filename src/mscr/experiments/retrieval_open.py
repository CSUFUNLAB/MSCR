"""Open-question checkpoint recovery, process controls and scoring."""

from collections import Counter
import contextlib
import io
import math
import statistics
import warnings

from . import retrieval_agent as agent
from . import retrieval_store as native
from .retrieval_audit import audit, repeat, simulate
from .retrieval_io import Roles, h, read_private, require, sig, write_table


def _run_case(item, roles, methods, *, lookup=None, controls=True):
    """Model-visible execution. Reference answers and historical scores are absent."""
    task = dict(item, _ask=roles)
    doc = task.get("doc")
    if doc is None:
        prep = agent.plan(task, roles)
        response = task.get("initial")
        if lookup is not None and prep["route"] == "search":
            response = lookup(prep["query"])
        doc = agent.initial(task, roles, prep, (response or {}).get("sources", []))
    scout = task["plan"] = agent.plan(task, roles, doc)
    if lookup is not None:
        task["observation"] = lookup(scout["query"]) if scout["route"] == "search" else None
    if task["observation"] is not None:
        require(len(task["observation"]["sources"]) <= 5)
    fresh, receipt = agent.refreshed(task, doc)
    native.create(task, doc, fresh, receipt)
    outputs, variants, tests = {}, [], []
    try:
        before, context, _, _ = native.openbase(task)
        for method in methods:
            require(method in agent.TABLE, "unknown comparison method")
            plan = agent.execute(task, method, roles)
            committed = native.finish(task, method, before, plan["target"], context)
            result = dict(id=task["id"], method=method, **plan, commit=committed)
            verdict = audit(task, result)
            require(verdict["pass_contract"], "open-question contract violation")
            outputs[method] = result
            if not controls:
                continue
            if method == "MSCR":
                for kind in ("clean", "equivalent", "duplicate", "transient"):
                    control = simulate(task, kind, result)
                    if control is not None:
                        require(control["rolled_back"])
                        tests.append(dict(kind=kind, answer=control["answer"],
                                          allowed=control["decision"]["state"] in ("pass", "equivalent")))
            if (method in ("MSCR", "Direct", "Full")
                    and result["detail"]["reason"] in ("update", "resume_verifier")):
                draws = ["1", "2"]
                if method == "MSCR" and result["target"]["a"]["source"] != before["a"]["source"]:
                    draws.append("stale")
                for draw in draws:
                    value, allowed = repeat(task, result, draw)
                    if draw == "stale":
                        tests.append(dict(kind="stale_source", answer=value, allowed=allowed))
                    else:
                        variants.append(dict(method=method, answer=value, allowed=allowed))
    finally:
        task["_db"].close()
    return dict(doc=doc, scout=scout, receipt=receipt, observation=task["observation"],
                methods=outputs, variants=variants, controls=tests)


def run_question(question, *, text, lookup, task_id="demo", methods=("MSCR",), dynamic=False,
                 checkpoint=None, controls=False):
    """Execute new role calls and query an injected evidence source.

    The adapter passes only the generated query to lookup. Return None for a
    withheld tool call. The caller owns data access and any network policy.
    """
    require(isinstance(question, str) and question.strip() and callable(lookup))
    require(methods and len(set(methods)) == len(methods) and set(methods) <= set(agent.TABLE))
    item = dict(id=task_id, q=question, doc=checkpoint, observation=None)
    answer = _run_case(item, Roles(67, text=text), methods, lookup=lookup, controls=controls)
    if dynamic and answer["receipt"]["status"] == "updated":
        from .retrieval import materialize_case, run_dynamic
        evidence = materialize_case(task_id, question, answer["doc"], answer["scout"]["query"],
                                    answer["observation"])
        answer["dynamic"] = run_dynamic(evidence, text=text)
    return answer


def _official_score(dataset, prediction, reference):
    """Import caller-installed benchmark packages only at independent grading time."""
    if not prediction.strip():
        return 0.
    with contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if dataset == "GAIA":
            from scorer import question_scorer
            return float(question_scorer(prediction, reference))
        require(dataset == "AssistantBench")
        from evaluation.evaluator import question_scorer
        try:
            score = float(question_scorer(prediction, reference)[0])
        except (TypeError, AttributeError, KeyError, IndexError, ValueError, ZeroDivisionError, OverflowError):
            return 0.
        return score if 0 <= score <= 1 else 0.


def _full(score):
    return int(math.isclose(score, 1, abs_tol=1e-12, rel_tol=0))


def _summarize(rows, controls, variants, coverage):
    main, interventions, repeats, sources = [], [], [], []
    for group in ("GAIA", "AssistantBench", "All"):
        def subset(sequence):
            return [r for r in sequence if group in ("All", r["dataset"])]

        # The benchmarks have distinct score scales. Do not pool their means.
        methods = () if group == "All" else ("Initial", *agent.TABLE)
        for method in methods:
            selected = [r for r in subset(rows) if r["method"] == method]
            n = len(selected)
            count = lambda field: sum(x[field] for x in selected)
            main.append(dict(group=group, method=method, n=n, wrong0=n-count("initial"),
                             right0=count("initial"), repaired=count("fixed"), harmed=count("harm"),
                             full=count("ok"), mean_score=round(statistics.mean(x["score"] for x in selected), 6),
                             avg_commit_writes=round(count("writes") / n, 4),
                             avg_calls=round(count("calls") / n, 4), avg_tokens=round(count("tokens") / n, 4)))
        for kind in ("clean", "equivalent", "duplicate", "transient", "stale_source"):
            selected = [r for r in subset(controls) if r["kind"] == kind]
            passed = sum(x["allowed"] for x in selected)
            interventions.append(dict(
                group=group, condition=kind, n=len(selected), same_answer=sum(x["same"] for x in selected),
                full=sum(x["ok"] for x in selected), passed=passed, rejected=len(selected)-passed,
                full_but_rejected=sum(x["ok"] and not x["allowed"] for x in selected)))
        for method in ("MSCR", "Direct", "Full"):
            selected = [r for r in subset(variants) if r["method"] == method]
            prior = [r for r in selected if r["before"]]
            lost = [r for r in prior if not r["ok"]]
            unique = lambda sequence: len({x["key"] for x in sequence})
            repeats.append(dict(
                group=group, method=method, applied=unique(selected), runs=len(selected),
                changed=sum(not x["same"] for x in selected),
                procedural_failure=sum(not x["allowed"] for x in selected),
                full_count=sum(x["ok"] for x in selected),
                mean_score=round(statistics.mean(x["score"] for x in selected), 6),
                original_full=unique(prior), reruns_of_full=len(prior), lost=len(lost), lost_tasks=unique(lost)))
    for section in ("GAIA L1", "GAIA L2", "AssistantBench dev", "All"):
        selected = [r for r in coverage if section in ("All", r["section"])]
        sources.append(dict(section=section, n=len(selected), **{
            field: sum(r[field] for r in selected)
            for field in ("search", "snippets", "opened", "used", "withheld", "local")}))
    initial_errors = Counter(r["key"] for r in rows if not r["initial"])
    recovered = {r["key"] for r in rows if r["fixed"]}
    failures = [dict(initially_incomplete=len(initial_errors), repaired_by_any=len(recovered),
                     unrecovered=len(set(initial_errors) - recovered))]
    return dict(summary=main, controls=interventions, repeat=repeats, coverage=sources, failures=failures)


def replay_open(root, output=None, *, official=False):
    """Re-execute all nine methods. Grade only after freezing the generated outputs."""
    cache = read_private(root, "responses")
    records = {k: _run_case(item, Roles(67, cache=cache), agent.TABLE)
               for k, item in read_private(root, "open").items()}
    require(len(records) == 64)
    labels = read_private(root, "grading")
    refs = read_private(root, "references") if official else {}
    rows, controls, variants, coverage = [], [], [], []
    for key, run in records.items():
        label = labels[key]
        ds = label["dataset"]
        require(sig(run["doc"]) == label["checkpoint"] and sig(run["scout"]) == label["plan"])
        for method, branch in run["methods"].items():
            require(sig(branch) == label["policies"][method], "historical branch mismatch")

        def score(answer):
            expected = label["scores"][h(answer)]
            if not official:
                return expected
            value = _official_score(ds, answer, refs[key])
            require(abs(value - expected) <= 1e-12, "official scorer differs from archived score")
            return value

        receipt = run["receipt"]
        coverage.append(dict(section=label["section"], search=receipt["search"],
                             snippets=len((run["observation"] or {}).get("sources", [])),
                             opened=receipt["opened"], used=receipt["content"],
                             withheld=receipt["status"] == "egress_withheld", local=receipt["status"] == "local"))
        before = run["doc"]["initial"]["b"]["answer"]
        was_correct = _full(score(before))
        answers = {"Initial": before}
        for method, branch in run["methods"].items():
            answers[method] = branch["commit"]["obs"]["final"]["b"]["answer"]
        for method, value in answers.items():
            predicted = score(value)
            good = _full(predicted)
            branch = run["methods"].get(method)
            calls = branch["detail"]["calls"] if branch else run["doc"]["calls"]
            rows.append(dict(key=key, dataset=ds, method=method, initial=was_correct, score=predicted,
                             ok=good, fixed=good * (1-was_correct), harm=(1-good) * was_correct,
                             writes=len(branch["commit"]["obs"]["received"]) if branch else 0,
                             calls=len(calls), tokens=sum(r["total_tokens"] for r in calls)))
        for v in run["controls"]:
            controls.append(dict(dataset=ds, kind=v["kind"], allowed=v["allowed"],
                                 same=v["answer"] == answers["MSCR"], ok=_full(score(v["answer"]))))
        for v in run["variants"]:
            base = answers[v["method"]]
            predicted = score(v["answer"])
            variants.append(dict(dataset=ds, key=key, method=v["method"], before=_full(score(base)),
                                 allowed=v["allowed"], same=v["answer"] == base,
                                 ok=_full(predicted), score=predicted))
    totals = _summarize(rows, controls, variants, coverage)
    for name, data in totals.items():
        write_table(output, "open_" + name + ".csv", data)
    return totals
