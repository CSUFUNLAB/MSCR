"""Maintainer export of private, labelled replay inputs. Never writes inside the repository."""

import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from mscr.experiments.retrieval import materialize_case
from mscr.experiments.retrieval_io import dump, h, require, sig

METHODS = ("Direct", "MSCR", "Full", "DoVer", "ReIn", "Reflexion", "Self-Refine",
           "SupervisorAgent", "SupervisorAll")


def checked(path, digest):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, "archive checksum mismatch")
    return raw


class Study:
    def __init__(self, source, phase, digest):
        self.source = source
        self.base = source / "MSCR_research_review" / f"phase{phase}" / "run"
        self.locks = json.loads(checked(self.base / "private_sha256.json", digest))

    def raw(self, name):
        path = self.base / name
        return checked(path, self.locks[path.relative_to(self.source).as_posix()])

    def load(self, name):
        return json.loads(self.raw(name))

    def response(self, case, request_key):
        r = self.load(f"calls/{case}/{request_key}.json")
        require(r["key"] == request_key == sig(r["request"]))
        usage = {k: r["usage"][k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
        require(usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"])
        return dict(reply=r["reply"], finish=r["finish"], usage=usage)


def references(source, tasks, meta, lock):
    import pyarrow.parquet as pq
    gaia = source / "datasets/GAIA/2023/validation/metadata.parquet"
    raw = checked(gaia, lock["data"])
    validation = pq.read_table(io.BytesIO(raw), columns=["task_id", "Final answer", "Question"]).to_pylist()
    dev = checked(source / "MSCR_research_review/phase66/inputs/ab.jsonl", lock["assistant"])
    assistant = [json.loads(s) for s in dev.decode("utf-8-sig").splitlines() if s.strip()]
    result = {}
    for key, question in tasks.items():
        i = int(key[1:])
        if meta[key]["ds"] == "GAIA":
            r = validation[i]
            require(r["task_id"] == meta[key]["source"] and r["Question"] == question)
            result[key] = r["Final answer"]
        else:
            r = assistant[i]
            require(r["id"] == meta[key]["source"] and r["task"] == question)
            result[key] = r["answer"]
    return result


def export(source, folder):
    require(not folder.resolve().is_relative_to(REPO), "private inputs must live outside the repository")
    folder.mkdir(exist_ok=True, parents=True)
    files = {}

    def save(name, payload):
        data = gzip.compress(dump(payload).encode("utf-8"), mtime=0)
        files[name] = hashlib.sha256(data).hexdigest()
        path = folder / (name + ".json.gz")
        if path.exists():
            require(json.loads(gzip.decompress(path.read_bytes())) == json.loads(dump(payload)),
                    "refusing to overwrite different private inputs")
            files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            path.write_bytes(data)

    def config(path):
        return json.loads((source / path / "manifest.json").read_bytes())

    open_base = "output/MSCR_phase67/verified"
    info = config(open_base)
    qa = Study(source, 67, info["traces"])
    dyn = Study(source, 68, config("output/MSCR_phase68")["ledger"])
    seal = config("output/MSCR_phase81/search")["seal"]
    decisions = {}
    for cal in (1, 2):
        name = f"cal{cal}.json"
        path = source / "MSCR_research_review/phase81/search/run" / name
        decisions[cal] = json.loads(checked(path, seal["files"][name]))["records"]
    tasks = {t["id"]: t["q"] for t in map(json.loads, qa.raw("eligible.jsonl").splitlines())}
    meta = qa.load("eligible_meta.json")
    dynamic = dyn.load("cases.json")
    require(len(tasks) == 64 and len(dynamic) == 53 and set(dynamic) == qa.load("web1.json").keys())
    db = dyn.load("db.lock.json")
    frozen, labels = {1: {}, 2: {}}, {}
    initial, fresh = qa.load("web0.json"), qa.load("web1.json")
    public, responses, grading = {}, {}, {}

    def scores(file, keys):
        name = f"{open_base}/{file}"
        raw = checked(source / name, info["output"][name])
        records = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        return {tuple(r[k] for k in keys): r for r in records}

    outcomes = scores("02_per_task.csv", ("id", "method"))
    repeats = scores("09_repeat_details.csv", ("id", "method", "draw"))
    for key, question in tasks.items():
        legacy = (qa.base / "init" / f"{key}.json").exists()
        doc = qa.load(("init/" if legacy else "new/") + key + ".json")
        decision = qa.load(f"nextplan/{key}.json")
        stamp = qa.load(f"meta/{key}.json")
        obs = fresh.get(key)
        require(sig(doc) == decision["parent"])
        require(hashlib.sha256(qa.raw(f"database/{key}.sqlite")).hexdigest() == stamp["checkpoint"])
        require(hashlib.sha256(qa.raw(f"retrieved/{key}.json")).hexdigest() == stamp["retrieved"])
        if obs:
            require(sig(obs) == qa.load(f"retrieved/{key}.json")["receipt"]["receipt"])
            case = materialize_case(key, question, doc, decision["query"], obs)
            require(case == dynamic[key])
            require(hashlib.sha256(dyn.raw(f"initial/{key}.sqlite")).hexdigest() == db[key]["sha"])
            labels[key] = dict(dataset=meta[key]["ds"], seal={})
            for cal in (1, 2):
                pair = decisions[cal][key]
                labels[key]["seal"][cal] = sig(pair)
                require(pair["on"]["checkpoint"] == pair["off"]["checkpoint"] == db[key]["snapshot"])
                require(pair["on"]["jobs"] == pair["off"]["jobs"])
                for request_id, n in pair["on"]["jobs"]:
                    record = dyn.response(key, request_id)
                    require(record["usage"]["total_tokens"] == n)
                    frozen[cal][request_id] = record
        public[key] = dict(id=key, q=question, doc=doc if legacy else None, initial=initial.get(key),
                           observation=obs, checkpoint=stamp["checkpoint"])
        request_keys = {decision["call"]["key"]}
        if not legacy:
            request_keys.add(doc["prep"]["call"]["key"])
            request_keys.update(c["key"] for c in doc["calls"])
        scores_by_digest, policies = {}, {}

        def remember(prediction, score):
            amount = float(score)
            require(scores_by_digest.setdefault(h(prediction), amount) == amount)

        remember(doc["initial"]["b"]["answer"], outcomes[key, "Initial"]["score"])
        for method in METHODS:
            archived = qa.load(f"out/{method}/{key}.json")
            policies[method] = sig(archived)
            request_keys.update(c["key"] for c in archived["detail"]["calls"])
            row = outcomes[key, method]
            answer = archived["commit"]["obs"]["final"]["b"]["answer"]
            require(h(answer) == row["answer_hash"])
            remember(answer, row["score"])
            for draw in ("1", "2", "stale"):
                if (key, method, draw) in repeats:
                    extra = qa.load(f"continuations/{method}/{draw}/{key}.json")
                    request_keys.add(extra["call"]["key"])
                    remember(extra["output"], repeats[key, method, draw]["score"])
        for request_id in request_keys:
            responses[request_id] = qa.response(key, request_id)
        grading[key] = dict(dataset=meta[key]["ds"], section=meta[key]["section"], policies=policies,
                            scores=scores_by_digest, checkpoint=sig(doc), plan=sig(decision))
    save("dynamic", dynamic)
    save("reader1", frozen[1])
    save("reader2", frozen[2])
    save("dynamic_audit", labels)
    save("open", public)
    save("responses", responses)
    save("grading", grading)
    save("references", references(source, tasks, meta, qa.load("eligible.lock.json")))
    path = folder / "manifest.json"
    manifest = dict(usage="Private local replay only. Do not redistribute.", files=files)
    if path.exists():
        require(json.loads(path.read_bytes()) == manifest, "existing manifest differs")
    else:
        path.write_text(dump(manifest) + "\n", encoding="utf8")
    print(f"Verified {len(public)} open and {len(dynamic)} dynamic checkpoints.")


if __name__ == "__main__":
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("source", type=Path, help="Original research workspace")
    command.add_argument("folder", type=Path, help="New private export folder outside the repository")
    args = command.parse_args()
    export(args.source.resolve(), args.folder.resolve())
