"""Export minimal private inputs from the original TeamBench experiments."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def identity(obj):
    return digest(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode())


def read(file):
    return json.loads(file.read_bytes())


def require(test):
    if not test:
        raise ValueError("TeamBench source verification failed")


def record(call):
    u = call["usage"]
    require(u["total_tokens"] == u["prompt_tokens"] + u["completion_tokens"])
    return dict(request=identity(call["request"]), reply=call["reply"], tokens=u["total_tokens"])


def extract(job):
    base, mode, model, key, fault, task = job
    is_repeat = mode == "repeat"
    directories = (["clean/checkpoint", "fault/checkpoint"] if is_repeat else ["parent", "fault"])
    files = [{k: read(base / folder / k) for k in ("a", "b", "annotation", "cursor", "public", "memo")}
             for folder in directories]
    require(files[0]["public"] == files[1]["public"])
    require(files[0]["public"]["docs"] == task.corpus_files)
    require(files[0]["public"]["question"] == task.brief_md)
    require({s for s in ("a", "b") if files[0][s] != files[1][s]} == set(fault))
    branches, calls = {}, {}

    if is_repeat:
        summary = read(base / "complete.json")
        tags = {"clean_run", "fault_run", *summary["probes"]}
        for seq in summary["arms"].values():
            tags.update(seq)

        def response(tag):
            return [record(json.loads(s)) for s in (base / tag / "calls.jsonl").read_bytes().splitlines()]

        memo = [response(tag)[0] for tag in ("clean", "fault")]
        selected = summary["selected"]
    else:
        source = read(base / "methods.json")
        stock = read(base / "stock.json")
        init = read(base / "checkpoint.json")
        tags = {"clean_initial_zero", "base_initial_zero"}
        for method in ("ETAC", "Direct", "Full"):
            tags.update(source[method]["applications"][:1])
        tags.update(v["tag"] for v in source["ETAC"]["trace"])
        selected = list(filter(None, source["ETAC"]["scope"].split("|")))

        def by_key(k):
            response = record(read(base / "calls" / (k + ".json")))
            require(k == response["request"])
            return response

        memo = [by_key(k) for k in init["ids"]]
    for tag in sorted(tags):
        path = base / tag if is_repeat else base / "runs" / tag
        log = read(path / "audit.json")
        calls[tag] = response(tag) if is_repeat else [by_key(k) for k in log["calls"]]
        require(tag == log["tag"] and len(calls[tag]) == 3)
        require(log["K"] and log["R"] and log["intact"] and log["isolated"])
        if is_repeat:
            score = read(base.parent.parent / "grades" / key / tag / "reports" / "score.json")["pass"]
        else:
            score = stock[tag]["score"]
        branches[tag] = dict(seal=identity({k: log[k] for k in
                                           ("scope", "seed", "before", "source", "boundary", "after",
                                            "direct", "parts", "R", "K", "S")}),
                             official=bool(score))
    public = dict(case=key, model=model, fault=fault, mode=mode, info=files[0]["public"],
                  annotations=[x["annotation"] for x in files], memo=memo, calls=calls)
    private = dict(versions=[identity(x) for x in files], branches=branches,
                   selected=selected, expected=task.expected)
    return public, private


def export(replicates, batch, upstream, private):
    if private.resolve().is_relative_to(REPO):
        raise ValueError("export outside the repository")
    # Import only the maintainer's existing, trusted installation of TeamBench.
    sys.path.insert(0, str(upstream.resolve()))
    from generators.gen_ir1_evidence_qa import Generator as Budget
    from generators.gen_ir2_misinformation_trap import Generator as Code
    generators = {"IR1": Budget(), "IR2": Code()}
    jobs = []
    for template, index, fault, check in read(replicates / "freeze.json")["jobs"]:
        task = generators[template].generate(index)
        require(identity(task.corpus_files) == check)
        key = f"{template}_{index}"
        jobs.append((replicates / "cases" / key, "repeat", "qwen-local", key, fault, task))
    for model in ("qwen", "phi"):
        for base in sorted((batch / model).glob("IR*_*")):
            template, index = base.name.split("_")
            task = generators[template].generate(int(index))
            fault = read(base / "checkpoint.json")["loss"]
            jobs.append((base, "batch", model, base.name, fault, task))
    require(len(jobs) == 236)
    private.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        records = list(pool.map(extract, jobs))
    locks = {}
    for name, rows in (("files", [p for p, _ in records]), ("grades", [q for _, q in records])):
        raw = json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()
        file = private / (name + ".json.gz")
        if file.exists():
            require(gzip.decompress(file.read_bytes()) == raw)
        else:
            file.write_bytes(gzip.compress(raw, mtime=0))
        locks[name] = digest(file.read_bytes())
    manifest = dict(usage="Private local replay only. Do not redistribute.", files=locks)
    file = private / "manifest.json"
    if file.exists():
        require(read(file) == manifest)
    else:
        file.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
    print("Verified", len(records), "model-checkpoints,", sum(len(p["calls"]) for p, _ in records),
          "physical branches")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replication", type=Path)
    parser.add_argument("batch", type=Path)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("private", type=Path)
    args = parser.parse_args()
    export(args.replication, args.batch, args.upstream, args.private)
