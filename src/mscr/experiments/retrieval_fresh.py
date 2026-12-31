"""Local inference on a new question with an approved, offline evidence corpus."""

import argparse
import contextlib
import json
from pathlib import Path
import sqlite3

from .backend import LocalModel
from .retrieval import words
from .retrieval_agent import TABLE
from .retrieval_io import require
from .retrieval_open import run_question


def public_question(record):
    """Select only the public task field from an exported benchmark record."""
    names = [k for k in ("Question", "task", "question") if k in record]
    require(len(names) == 1, "supply one GAIA Question, AssistantBench task or question")
    value = record[names[0]]
    require(isinstance(value, str) and value.strip(), "empty task")
    if record.get("file_name") and not record.get("attachment_text"):
        raise ValueError("supply locally extracted attachment_text for file tasks")
    if record.get("attachment_text"):
        value += "\nAttachment:\n" + record["attachment_text"][:3350]
    return value


def local_lookup(corpus):
    """Rank local excerpts only. This function never follows a document URL."""
    sources = [{"title": r["title"], "url": r["url"], "excerpt": r["excerpt"]} for r in corpus]
    require(len({x["url"] for x in sources}) == len(sources), "duplicate corpus URL")
    require(all(isinstance(value, str) for x in sources for value in x.values()))

    def search(query):
        tokens = words(query)
        if not tokens:
            return None
        raw = " OR ".join('"' + token + '"' for token in tokens)
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE VIRTUAL TABLE docs USING fts5(title, body, tokenize='unicode61')")
            db.executemany("INSERT INTO docs(title,body) VALUES(?,?)",
                           ((r["title"], r["excerpt"]) for r in sources))
            ids = db.execute("SELECT rowid FROM docs WHERE docs MATCH ? ORDER BY rank,rowid LIMIT 5",
                             (raw,)).fetchall()
        if not ids:
            return None
        return dict(query=query, sources=[sources[i-1].copy() for (i,) in ids],
                    page=dict(opened=False, lines=[]))

    return search


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path, help="one public task as a JSON object")
    parser.add_argument("corpus", type=Path, help="JSON array of approved title/url/excerpt objects")
    parser.add_argument("--url", required=True, help="loopback llama.cpp endpoint")
    parser.add_argument("--model", required=True, help="local model alias")
    parser.add_argument("--all-methods", action="store_true")
    parser.add_argument("--dynamic", action="store_true", help="also run calibrated scope selection on updated evidence")
    parser.add_argument("--controls", action="store_true", help="include controls and verifier repeats")
    parser.add_argument("--task-id", default="demo", help="opaque identifier used only for seeds")
    args = parser.parse_args()
    question = public_question(json.loads(args.record.read_bytes()))
    lookup = local_lookup(json.loads(args.corpus.read_bytes()))
    model = LocalModel(args.url, args.model)
    run = run_question(question, text=model.text, lookup=lookup, task_id=args.task_id,
                       methods=TABLE if args.all_methods else ["MSCR"],
                       dynamic=args.dynamic, controls=args.controls)
    result = {}
    for method, branch in run["methods"].items():
        calls = branch["detail"]["calls"]
        obs = branch["commit"]["obs"]
        result[method] = dict(answer=obs["final"]["b"]["answer"], writes=len(obs["received"]),
                              calls=len(calls), tokens=sum(c["total_tokens"] for c in calls))
    summary = dict(status=run["receipt"]["status"], methods=result,
                   controls=[dict(kind=r["kind"], allowed=r["allowed"]) for r in run["controls"]],
                   repeats=len(run["variants"]),
                   dynamic=[fold["rows"] for fold in run.get("dynamic", [])])
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
