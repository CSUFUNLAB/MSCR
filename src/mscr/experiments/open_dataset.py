"""Batch fresh GAIA and AssistantBench runs with authorized local evidence."""

import argparse
from collections import defaultdict
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import statistics

from .backend import LocalModel
from .retrieval import words
from .retrieval_agent import TABLE
from .retrieval_fresh import public_question
from .retrieval_io import dump, h, require, sig, write_table
from .retrieval_open import _full, _official_score, run_question


SCHEMAS = {
    "GAIA": ("task_id", "Question", "Final answer"),
    "AssistantBench": ("id", "task", "answer"),
}


def records(path, columns=None):
    """Use original field names. Never read arbitrary paths from input records."""
    path = Path(path)
    if path.suffix.lower() == ".parquet":
        import pyarrow.parquet as pq

        source = pq.ParquetFile(path)
        names = [k for k in columns if k in source.schema_arrow.names] if columns else None
        for batch in source.iter_batches(columns=names):
            yield from batch.to_pylist()
    elif path.suffix.lower() in (".jsonl", ".ndjson"):
        with path.open(encoding="utf-8-sig") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)
    else:
        data = json.loads(path.read_bytes())
        require(isinstance(data, list), "Expected a JSON array or a JSONL file")
        yield from data


def tasks(inputs, *, attachments=None, text_only=False, limit=None, labelled=False):
    """Return model-facing tasks, separate evaluator labels and per-dataset coverage."""
    require(inputs and (limit is None or limit > 0), "Supply inputs and a positive limit, if used")
    extracts = json.loads(Path(attachments).read_bytes()) if attachments else {}
    require(isinstance(extracts, dict), "Expected an attachment text mapping")
    public, refs, counts, seen = [], {}, {}, set()
    for dataset, path in inputs.items():
        ident, field, gold = SCHEMAS[dataset]
        columns = [ident, field, "file_name", "attachment_text"] + ([gold] if labelled else [])
        stat = counts[dataset] = dict(total=0, excluded_files=0, above_limit=0, selected=0)
        for row in records(path, columns):
            stat["total"] += 1
            raw = row[ident]
            require(type(raw) in (str, int) and str(raw).strip(), "Missing task identifier")
            key = sig([dataset, str(raw)])
            require(key not in seen, "Duplicate task identifier")
            seen.add(key)
            file = row.get("file_name") or ""
            require(isinstance(file, str), "Invalid file name")
            if text_only and (file or row.get("attachment_text")):
                stat["excluded_files"] += 1
                continue
            if limit and stat["selected"] >= limit:
                stat["above_limit"] += 1
                continue
            attachment = row.get("attachment_text") or (extracts.get(file) if file else None)
            if attachment is not None:
                require(isinstance(attachment, str) and attachment.strip(), "Empty attachment text")
            question = public_question({field: row[field], "file_name": file,
                                        "attachment_text": attachment})
            public.append(dict(dataset=dataset, key=key, question=question))
            if labelled:
                value = row.get(gold)
                require(isinstance(value, str) and value.strip()
                        and value.strip() != "?", "Official grading requires released labels")
                refs[key] = value
            stat["selected"] += 1
        require(stat["selected"], "No eligible questions in " + dataset)
    return public, refs, counts


def documents(path):
    folder = Path(path)
    if folder.is_dir():
        for file in sorted(folder.iterdir()):
            if (file.suffix.lower() in (".txt", ".md") and file.is_file()
                    and not file.is_symlink() and file.resolve().parent == folder.resolve()):
                yield dict(url="local:" + h(file.name), title=file.stem,
                           excerpt=file.read_text(encoding="utf-8-sig"))
    else:
        for row in records(folder, ["url", "title", "excerpt", "text"]):
            yield dict(url=row["url"], title=row["title"],
                       excerpt=row.get("excerpt") or row.get("text"))


@contextmanager
def evidence(path):
    """Index approved local excerpts once. Treat URLs as opaque identifiers."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE docs USING fts5(title, body, url UNINDEXED, tokenize='unicode61')")
        urls = set()
        for item in documents(path):
            require(all(isinstance(v, str) and v.strip() for v in item.values()), "Incomplete document")
            require(item["url"] not in urls, "Duplicate document URL")
            urls.add(item["url"])
            db.execute("INSERT INTO docs VALUES(?,?,?)", (item["title"], item["excerpt"], item["url"]))
        require(urls, "An approved local corpus is required")

        def lookup(query):
            terms = " OR ".join('"' + token + '"' for token in words(query))
            if not terms:
                return None
            hits = db.execute("SELECT title,body,url FROM docs WHERE docs MATCH ? "
                              "ORDER BY rank,rowid LIMIT 5", (terms,))
            sources = [dict(title=t, url=u, excerpt=b) for t, b, u in hits]
            if not sources:
                return None
            return dict(query=query, sources=sources, page=dict(opened=False, lines=[]))

        yield lookup, len(urls)


def predict(public, lookup, text, methods=("MSCR",)):
    """No references enter this function. Charge shared role calls to each policy."""
    for task in public:
        run = run_question(task["question"], text=text, lookup=lookup,
                           task_id=task["key"], methods=methods)
        doc = run["doc"]
        answers = {}
        for name in ("Initial", *methods):
            branch = run["methods"].get(name)
            obs = branch["commit"]["obs"] if branch else None
            state = obs["final"] if obs else doc["initial"]
            calls = branch["detail"]["calls"] if branch else doc["calls"]
            usage = [c["total_tokens"] for c in calls]
            answers[name] = dict(answer=state["b"]["answer"], calls=len(calls),
                                 tokens=None if None in usage else sum(usage),
                                 writes=len(obs["received"]) if obs else 0)
        yield dict(key=task["key"], dataset=task["dataset"], question_hash=h(task["question"]),
                   status=run["receipt"]["status"], methods=answers)


def grade(public, refs, predictions, *, scorer=_official_score):
    """Join labels after the batch closes. Reject partial or mixed method panels."""
    expected = {t["key"]: (t["dataset"], h(t["question"])) for t in public}
    groups = defaultdict(list)
    methods = None
    for record in predictions:
        key = record["key"]
        dataset = record["dataset"]
        require(expected.pop(key, None) == (dataset, record["question_hash"]),
                "Duplicate or unpaired prediction")
        answers = record["methods"]
        if methods is None:
            methods = set(answers)
            require(methods in ({"Initial", "MSCR"}, {"Initial", *TABLE}), "Unknown method panel")
        require(set(answers) == methods, "Inconsistent methods")
        scores = {m: scorer(dataset, row["answer"], refs[key]) for m, row in answers.items()}
        require(all(0 <= x <= 1 for x in scores.values()), "Invalid benchmark score")
        before = _full(scores["Initial"])
        for method, score in scores.items():
            row = answers[method]
            after = _full(score)
            groups[dataset, method].append(dict(score=score, correct=after, initial=before,
                fixed=(1-before)*after, harm=before*(1-after), calls=row["calls"],
                tokens=row["tokens"], writes=row["writes"]))
    require(groups and not expected, "Missing predictions for selected questions")
    out = []
    for (dataset, method), rows in sorted(groups.items()):
        n = len(rows)
        totals = {k: sum(r[k] for r in rows) for k in ("initial", "correct", "fixed", "harm")}
        averages = {"mean_" + k: round(statistics.mean(r[k] for r in rows), 6)
                    if all(r[k] is not None for r in rows) else None
                    for k in ("score", "calls", "tokens", "writes")}
        out.append(dict(dataset=dataset, method=method, n=n, failed=n-totals["initial"],
                        **totals, **averages))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gaia", type=Path)
    parser.add_argument("--assistantbench", type=Path)
    parser.add_argument("--attachments", type=Path, help="JSON file_name to extracted text mapping")
    parser.add_argument("--text-only", action="store_true", help="Explicitly exclude file tasks")
    parser.add_argument("--limit", type=int, help="First N eligible records per dataset")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--url", help="Loopback llama.cpp origin")
    parser.add_argument("--model")
    parser.add_argument("--all-methods", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--official", action="store_true", help="Grade using installed official scorers")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--validate-only", action="store_true")
    mode.add_argument("--score-only", type=Path, help="Grade an existing predictions.jsonl")
    args = parser.parse_args()
    inputs = {k: v for k, v in (("GAIA", args.gaia), ("AssistantBench", args.assistantbench)) if v}
    if not inputs or (not args.validate_only and not args.output):
        parser.error("Supply at least one dataset and an output directory unless validating")
    if not args.score_only and not args.evidence:
        parser.error("--evidence is required for validation and fresh inference")
    labelled = args.official or bool(args.score_only)
    public, refs, counts = tasks(inputs, attachments=args.attachments, text_only=args.text_only,
                                 limit=args.limit, labelled=labelled)
    print(dump(counts))
    if not args.validate_only:
        args.output.mkdir(parents=True, exist_ok=True)
        if labelled and (args.output / "scores.csv").exists():
            parser.error("Choose an output directory without an existing scores.csv")
    predictions = args.score_only
    if not predictions:
        with evidence(args.evidence) as (lookup, size):
            print(f"Indexed {size} local documents")
            if args.validate_only:
                return
            if not args.url or not args.model:
                parser.error("Fresh inference requires --url and --model")
            model = LocalModel(args.url, args.model)
            methods = TABLE if args.all_methods else ("MSCR",)
            predictions = args.output / "predictions.jsonl"
            with predictions.open("x", encoding="utf-8") as stream:
                for record in predict(public, lookup, model.text, methods):
                    stream.write(dump(record) + "\n")
                    stream.flush()
                    model.calls.clear()
    if labelled:
        write_table(args.output, "scores.csv", grade(public, refs, records(predictions)))


if __name__ == "__main__":
    main()
