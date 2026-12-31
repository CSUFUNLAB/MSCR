"""Verify and export the original fixed-evidence QA run to a separate private folder."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from mscr.experiments.retrieval_io import dump, sig, h, require
from mscr.experiments.retrieval_agent import TABLE


def checked(path, expected):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, "source checksum mismatch")
    return raw


def labels(source, records, manifest):
    import pyarrow.parquet as pq
    paths = {Path(k.replace("\\", "/")).name: (source / k.replace("\\", "/"), v)
             for k, v in manifest["inputs"].items()}

    def rows(name):
        return [json.loads(s) for s in checked(*paths[name]).decode("utf-8-sig").splitlines() if s.strip()]

    gaia = pq.read_table(io.BytesIO(checked(*paths["metadata.parquet"])),
                         columns=["task_id", "Question", "Final answer"]).to_pylist()
    assistant, gsm = rows("ab.jsonl"), rows("gsm.jsonl")
    answers = {}
    for task in records:
        i = int(task["id"][1:])
        if task["ds"] == "GAIA":
            r = gaia[i]
            require(task["source"] == r["task_id"] and task["q"] == r["Question"])
            value = r["Final answer"]
        elif task["ds"] == "AssistantBench":
            r = assistant[i]
            require(task["source"] == r["id"] and task["q"] == r["task"])
            value = r["answer"]
        else:
            r = gsm[i]
            require(task["q"] == r["question"] and task["family"] == h(r["seed_question"]))
            value = r["answer"]
        answers[task["id"]] = value
    return answers


def export(source, destination):
    require(not destination.resolve().is_relative_to(REPO), "keep replay data outside this repository")
    run = source / "MSCR_research_review/phase66/run"
    output = source / "output/MSCR_phase66"
    config = json.loads((output / "manifest.json").read_bytes())
    locks = json.loads(checked(run / "private.sha256.json", config["private_index_sha256"]))
    task_csv = checked(output / "03_tasks.csv", config["files"]["03_tasks.csv"])
    scores = {(r["id"], r["method"]): r
              for r in csv.DictReader(io.StringIO(task_csv.decode("utf-8-sig")))}

    def read(path):
        file = run / path
        return json.loads(checked(file, locks[file.relative_to(source).as_posix()]))

    tasks = [json.loads(s) for s in checked(run / "blind.jsonl", config["inputs"]["blind"]).splitlines()]
    require(len(tasks) == 119 and len(scores) == 1190)
    evidence = read("evidence.json")

    def prepare(t):
        key = t["id"]
        base = read("locked/" + key + ".json")
        require(base["data"] == sig(t))
        checks = {}
        requests = set()
        for method in ("Initial", *TABLE):
            entry = base if method == "Initial" else read(f"out/{method}/{key}.json")
            calls = entry["calls"] if method == "Initial" else entry["proposal"]["calls"]
            requests.update(c["k"] for c in calls)
            result = scores[key, method]
            checks[method] = dict(seal=sig(entry), prediction=result["prediction"], score=float(result["score"]))
        responses = {}
        for request_id in requests:
            r = read(f"calls/{key}/{request_id}.json")
            require(request_id == r["key"] == sig(r["request"]))
            usage = {k: r["usage"][k] for k in ("total_tokens", "completion_tokens", "prompt_tokens")}
            require(usage["total_tokens"] == usage["completion_tokens"] + usage["prompt_tokens"])
            responses[request_id] = dict(reply=r["reply"], usage=usage, finish=r["finish"])
        if t["mode"] == "file":
            # Recover the exact truncated attachment text visible in the first prompt.
            initial = read(f"calls/{key}/{base['calls'][0]['k']}.json")
            prompt = initial["request"]["messages"][1]["content"]
            prefix = "Task:\n" + t["q"] + "\nReference material (may be incomplete or irrelevant):\n"
            suffix = "\nSolve from scratch."
            require(prompt.startswith(prefix) and prompt.endswith(suffix))
            material = prompt[len(prefix):-len(suffix)]
        else:
            docs = evidence.get(key, {}).get("sources", [])
            material = "\n".join(f"[{j}] " + s["title"][:90] + " " + s["excerpt"][:330]
                                 for j, s in enumerate(docs, 1))
        public = dict(id=key, q=t["q"], material=material, input_digest=base["data"])
        return key, public, responses, dict(dataset=t["ds"], records=checks)

    with ThreadPoolExecutor(8) as pool:
        cases = list(pool.map(prepare, tasks))
    payloads = dict(tasks={k: t for k, t, _, _ in cases},
                    responses={k: r for _, _, logs, _ in cases for k, r in logs.items()},
                    grades={k: s for k, _, _, s in cases},
                    references=labels(source, tasks, config["inputs"]))
    destination.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, data in payloads.items():
        file = destination / (name + ".json.gz")
        raw = dump(data).encode()
        if file.exists():
            require(gzip.decompress(file.read_bytes()) == raw, "existing private export differs")
        else:
            file.write_bytes(gzip.compress(raw, mtime=0))
        files[name] = hashlib.sha256(file.read_bytes()).hexdigest()
    manifest = dict(usage="Private local replay only. Do not redistribute.", files=files)
    file = destination / "manifest.json"
    if file.exists():
        require(json.loads(file.read_bytes()) == manifest)
    else:
        file.write_text(dump(manifest) + "\n", encoding="utf8")
    print("Verified", len(cases), "tasks and", len(payloads["responses"]), "distinct model responses.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    export(args.source.resolve(), args.destination.resolve())
