"""Migrate the separate 120-window intervention cohort and its grading targets."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from export_dialogue import REPO, require, request_record, write_archive

sys.path.insert(0, str(REPO / "src"))
from mscr.host import digest


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def export(root, output):
    require(not output.is_relative_to(REPO), "keep the benchmark inputs outside this repository")
    prefix = root / "phase78"
    src = prefix / "fresh_data"
    checkpoint = prefix / "run/new"
    seal = read(checkpoint / "seal.json")
    meta = read(src / "meta.json")
    public = read(src / "public.json")
    targets = read(src / "private.json")
    require(digest(public) == meta["public_hash"] == seal["public"], "changed transcripts")
    require(digest(targets) == meta["private_hash"], "changed reference file")
    require(len(public) == 120 and public.keys() == targets.keys() == seal["records"].keys(),
            "incomplete intervention cohort")
    out = output / "controls"
    tasks, checks = [], {}
    for key in sorted(public):
        source = checkpoint / (key + ".json")
        require(sha(source) == seal["records"][key], "changed checkpoint")
        item = read(source)
        model = item["model"]
        requests = {}
        ids = []
        for bill in item["packet"]["bills"]:
            rid = bill["id"]
            path = prefix / "run/cache/calls" / model / key / (rid + ".json")
            ref = (rid, path.relative_to(root), item["requests"][rid])
            requests[rid] = request_record(root, ref, sys.modules[__name__])
            ids.append(rid)
        require(len(ids) == 2, "expected two recovery responses")
        checks[key] = {"MSCR": digest(item["packet"])}
        tasks.append(dict(
            key=key, cohort="test78", dataset="MultiWOZ 2.2", model=model,
            model_name="Qwen3-4B", public=public[key], service_id="shared",
            initial=item["base"], pin=item["pin"], arms={"MSCR": ids}, requests=requests,
        ))
    write_archive(out / "tasks.jsonl.gz", tasks)
    write_archive(out / "reference.json.gz", [targets])
    write_archive(out / "checks.json.gz", [checks])
    print(len(tasks), "private intervention checkpoints exported")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Original research tree")
    parser.add_argument("--output", type=Path, required=True, help="Private dialogue archive")
    args = parser.parse_args()
    export(args.source.resolve(), args.output.resolve())
