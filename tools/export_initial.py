"""Export and verify the original initial-model calls in a private dialogue archive."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from mscr.experiments import dialogue, initial

ORIGINS = {
    "held": "phase54",
    "hist": "phase54_history",
    "rebuild": "phase54_transfer",
    "extra": "phase55/extend/run",
}


def recover_call(directory, row, bill):
    path = (directory / row["start"] / row["key"] / (bill["id"] + ".json")).resolve()
    if not path.is_relative_to(directory):
        raise ValueError("Bad archive path")
    record = json.loads(path.read_bytes())
    payload = json.dumps(record["request"], sort_keys=True, ensure_ascii=False).encode()
    usage = record["usage"]
    if (sha256(payload).hexdigest() != bill["id"] or record["id"] != bill["id"]
            or record["finish"] != bill["finish"] or not isinstance(record["reply"], str)
            or usage["total_tokens"] != bill["tokens"]
            or usage["prompt_tokens"] + usage["completion_tokens"] != bill["tokens"]):
        raise ValueError("Invalid archived initial call")
    return dict(bill, reply=record["reply"])


def export_cohort(source, archive, cohort):
    calls = (source / ORIGINS[cohort] / "calls").resolve(strict=True)
    dest = (archive / "initial").resolve()
    if dest.is_relative_to(REPO) or not dest.is_relative_to(archive):
        raise ValueError("Keep this private archive outside the repository")
    dest.mkdir(parents=True, exist_ok=True)
    records = {}
    for row in dialogue.rows(archive, cohort):
        expected = row["initial"]
        frozen = dict(model=row["start"], calls=[
            recover_call(calls, row, bill) for bill in expected["bills"]])
        actual = initial.create(row, dialogue.context(row["service"]), replay=frozen)
        if actual != expected or row["key"] in records:
            raise ValueError("Duplicate or mismatched initial checkpoint")
        records[row["key"]] = frozen
    if not records:
        raise ValueError("Empty cohort")
    content = json.dumps(records, allow_nan=False, ensure_ascii=True,
                         sort_keys=True, separators=(",", ":")).encode()
    with NamedTemporaryFile(dir=dest, delete=False) as stream:
        with gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as out:
            out.write(content)
    Path(stream.name).replace(dest / (cohort + ".json.gz"))
    print(cohort, len(records), "checkpoints verified and exported", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="Original research tree")
    parser.add_argument("--output", required=True, type=Path, help="Existing private dialogue archive")
    parser.add_argument("--cohort", choices=dialogue.COHORTS)
    args = parser.parse_args()
    for name in (args.cohort,) if args.cohort else dialogue.COHORTS:
        export_cohort(args.source.resolve(), args.output.resolve(), name)


if __name__ == "__main__":
    main()
