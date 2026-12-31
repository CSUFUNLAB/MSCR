"""Export private, read-only replay inputs from the historical experiment tree.

Run only with the original trusted environment. The public replay package
does not need that tree or the exporter after migration.
"""
import argparse
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


COHORTS = ("held", "hist", "rebuild", "extra")
REPO = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def write_archive(path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".partial")
    with temporary.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0, compresslevel=5) as out:
            for item in items:
                out.write((compact(item) + "\n").encode("utf8"))
    temporary.replace(path)


def project(data, fields):
    return {k: data[k] for k in fields if k in data}


def service_snapshot(world, cat, cohort):
    """Keep queryable columns and public display labels. No task annotations."""
    tables = {}
    if cohort == "rebuild":
        import transfer54
        for op, fields, _, seq, _ in transfer54.databases():
            records = {f"{i:04d}": project(item, fields) for i, item in enumerate(seq)}
            tables[op] = dict(mode="exact", revision=world.revs[op], rows=records)
    elif cohort == "extra":
        require(world.mode != "参数提交", "expected a record-set service")
        records = {f"{i:04d}": project(item, cat.fields[world.op])
                   for i, item in enumerate(world.rows)}
        tables[world.op] = dict(mode="lower", revision=world.rev, rows=records)
    else:
        for op, fields in cat.fields.items():
            if op in world.indices:
                mode = "array" if op.endswith("_lookup") else "exact"
                records = {uid: project(row, fields) for uid, row in world.rows[op].items()}
                tables[op] = dict(mode=mode, revision=world.revs[op], rows=records)
            elif op in world.bio:
                docs = world.bio[op].find()
                records = {str(row["_id"]): project(row, [*fields, "rating", "name"])
                           for row in docs}
                tables[op] = dict(mode="bi", revision=world.old.revision, rows=records,
                                  required=world.old.spec[op]["required"])
            else:
                records = {uid: project(row, fields) for uid, row in world.old.cross.data[op]}
                tables[op] = dict(mode="cross", revision=world.old.revision, rows=records)
    require(set(tables) == set(cat.fields), "incomplete service snapshot")
    for op, table in tables.items():
        require(table["rows"].keys() == cat.registry.display[op][1].keys(),
                "display column and service use different IDs")
    return dict(fields=cat.fields, labels=cat.labels, shared=cat.shared,
                display=cat.registry.display, aliases=world.mapping, tables=tables)


def request_record(root, request, v):
    request_id, path, sha = request
    source = (root / path).resolve()
    require(source.is_relative_to(root) and source.suffix == ".json", "unexpected cache path")
    require(v.sha(source) == sha, "changed cached reply")
    rec = v.read(source)
    q = rec["request"]
    require(rec["id"] == request_id, "incorrect request ID")
    messages = q["messages"]
    require([z["role"] for z in messages] == ["system", "user"], "unknown prompt format")
    prompt = [z["content"] for z in messages] + [q["grammar"], q["max_tokens"]]
    settings = project(q, ("model", "seed", "temperature", "top_p", "top_k",
                           "cache_prompt", "stream"))
    # Omit the original prompt copy, provider metadata and any machine paths.
    return dict(prompt=v.digest(prompt), settings=settings, reply=rec["reply"],
                tokens=rec["usage"]["total_tokens"], finish=rec["finish"])


def export_cohort(root, out, cohort):
    # The legacy launcher selects a cohort at import time. Isolate it in this
    # process and never invoke its inference entry point.
    sys.path.insert(0, str(root / "phase78"))
    sys.argv = [str(root / "phase78/run78.py"), cohort]
    import run78 as v
    table = root.parent / "output/MSCR_phase80/common_windows.csv"
    with table.open(encoding="utf-8-sig", newline="") as handle:
        methods = {z["key"]: (z["dataset"], z["model"]) for z in csv.DictReader(handle)
                   if z["arm"] == "MSCR" and z["source"] == cohort}
    require(methods.keys() == v.tasks.keys(), "cohort or window mismatch")
    services = {}
    for k in sorted(v.tasks):
        w, _, _, cat = v.rt.context(k)
        services[k if cohort == "extra" else "shared"] = service_snapshot(w, cat, cohort)
        if cohort != "extra":
            break
    roles = {model: {h: dict(consensus=s["consensus"]) for h, s in schema.items()}
             for model, schema in v.a.roles.items()}
    write_archive(out / "services" / (cohort + ".json.gz"),
                  [dict(services=services, roles=roles)])
    seen = set()
    checks = {}

    def tasks():
        for path in sorted((root / "phase81/run").glob(cohort + "_*.jsonl.gz")):
            manifest = v.read(path.with_suffix("").with_suffix(".json"))
            require(v.sha(path) == manifest["sha"], "candidate archive digest mismatch")
            with gzip.open(path, "rb") as handle:
                for line in handle:
                    record = json.loads(line)
                    k = record["key"]
                    require(k not in seen and not record["missing"], "duplicate or unpaired trial")
                    seen.add(k)
                    j = v.tasks[k]
                    initial, packet, _, pin, model = v.v.get(k)
                    require(record["public"] == v.digest(j) and record["pin"] == pin
                            and record["base"] == initial["pair"], "checkpoint mismatch")
                    require(set(j) == {"operation", "question", "announcement", "follow"},
                            "nonpublic fields present")
                    require(record["arms"]["MSCR"]["packet"] == v.digest(packet),
                            "historical packet mismatch")
                    requests = {}
                    arms = {}
                    checks[k] = {}
                    for arm, observed in record["arms"].items():
                        arms[arm] = []
                        checks[k][arm] = observed["packet"]
                        for ref in observed["requests"]:
                            rid = ref[0]
                            if rid not in requests:
                                requests[rid] = request_record(root, ref, v)
                            arms[arm].append(rid)
                        require(len(arms[arm]) == 2, "expected two model calls")
                        require(sum(requests[r]["tokens"] for r in arms[arm]) == observed["tokens"],
                                "usage mismatch")
                    dataset, name = methods[k]
                    yield dict(key=k, cohort=cohort, dataset=dataset, model=model,
                               model_name=name, start=v.rt.rot[k]["start"], public=j,
                               service_id=k if cohort == "extra" else "shared",
                               initial=initial, pin=pin, arms=arms, requests=requests)
        require(seen == set(v.tasks), "incomplete export")

    write_archive(out / "tasks" / (cohort + ".jsonl.gz"), tasks())
    write_archive(out / "checks" / (cohort + ".json.gz"), [checks])
    print(cohort, len(seen), "windows exported", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Original research tree")
    parser.add_argument("--output", type=Path, required=True, help="Private dialogue archive")
    parser.add_argument("--cohort", choices=COHORTS)
    args = parser.parse_args()
    root = args.source.resolve()
    out = args.output.resolve()
    require(not out.is_relative_to(REPO), "keep licensed inputs outside the repository")
    if args.cohort:
        require(os.environ.get("PYTHONHASHSEED") == "0" and __debug__,
                "Use PYTHONHASHSEED=0 and keep assertions enabled")
        export_cohort(root, out, args.cohort)
    else:
        for cohort in COHORTS:
            subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--source", str(root),
                 "--output", str(out), "--cohort", cohort],
                cwd=root, check=True,
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONHASHSEED": "0"},
            )


if __name__ == "__main__":
    main()
