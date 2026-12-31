"""Verify and minimize the private historical GPQA records for offline rescoring."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import re
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from mscr.experiments import gpqa

SUMMARY = "MSCR_EXT139_CROSS_MODEL_SUMMARY_20261022_FINAL_V3"
MANIFEST = "AHB_GPQA_EXT139_RECOVERY_EVAL_V1/manifests/gpqa_ext139_canonical_manifest_v1.json"
LABELS = "AHB_MAS_PROMPTBENCH_GPQA_OFFICIAL_DATA_V1/evaluator_only_labels.jsonl"
LEDGER_SHA = "2159c28893081071a0162bd815dfe6d6833a5326dcbaba7409538ff2e4d6ab61"
HASHES_SHA = "4abcc4569c619b04cb56345b746eda78079233bd069041a2ff2e655311c5ba3e"
CASES_SHA = "8a518580ea54cb9a22eec367483d75241e52f85ead93eb3ff4660c9ad619d9dd"
LABELS_SHA = "49f08752f1848c5712d3137166004978ce9654e1ac250440474a13a7197d98d8"


def require(ok):
    if not ok:
        raise ValueError("Inconsistent frozen GPQA source")


def pinned(path, expected, *, bom=False):
    raw = path.read_bytes()
    if bom:
        raw = raw.removeprefix(b"\xef\xbb\xbf")
    require(sha256(raw).hexdigest() == expected)
    return raw.decode("utf-8-sig")


def cohort(root):
    cases = json.loads(pinned(root / MANIFEST, CASES_SHA))["cases"]
    labels = {r["id"]: r["correct_letter"]
              for r in map(json.loads, pinned(root / LABELS, LABELS_SHA).splitlines())}
    ids = []
    for index, case in enumerate(cases, 1):
        require(case["extension_index"] == index and all(case["admission_basis"].values())
                and case["admission_basis"]["norepair_final_evaluator_failure"] is True)
        ids.append(case["task_id"])
    require(len(set(ids)) == len(ids) == gpqa.N)
    return ids, [labels[k] for k in ids]


def qwen(path, content, item):
    if path.suffix == ".csv":
        rows = [x for x in csv.DictReader(content.splitlines()) if x["case_id"] == item["task_id"]]
        require(len(rows) == 1 and rows[0]["provider_invalid_flag"] == "True"
                and rows[0]["dover_recovery_status"] == "PROVIDER_INVALID_TERMINAL"
                and item["method"] == "DOVER_SB")
        return "provider_invalid", None
    entries = [r for r in map(json.loads, content.splitlines())
               if r["scientifically_complete"] and r["before_fingerprints"]]
    require(len(entries) == 1)
    rec = entries[0]
    require(rec["case_id"] == item["task_id"] and rec["method"] == item["method"])
    # Check the stored solution against the fingerprint from the frozen result.
    files = list(path.parent.glob("*/runtime/checkpoints/*verification*.json"))
    require(len(files) == 1)
    solution = json.loads(files[0].read_bytes())["units"]["solution:v1"]
    value = solution["content"]
    require(sha256(json.dumps(value).encode()).hexdigest() == solution["content_hash"]
            == rec["after_fingerprints"]["solution:v1"])
    match = re.search(r"FINAL: ([A-D])$", value)
    require(match is not None)
    return "choice", match[1]


def result_record(record, item):
    require(record["task_id"] == item["task_id"] and record["method"] == item["method"]
            and int(record["index"]) == int(item["index"]))
    if record["status"] == "METHOD_OUTPUT_INVALID":
        return "method_output_invalid", None
    if record["status"] == "PROVIDER_INVALID_TERMINAL":
        return "provider_invalid", None
    require(record["status"] == "COMPLETED")
    choice = record["final_answer"]
    if not record["format_valid"]:
        require(choice not in gpqa.LETTERS)
        return "invalid_output", None
    return "choice", choice


def evidence(root, item, hashes, science):
    # Ignore the recorded drive and workspace folder. Only read inside the supplied tree.
    key = item["source_path"]
    parts = PureWindowsPath(key).parts[2:]
    path = root.joinpath(*parts).resolve()
    require(path.is_relative_to(root) and key in hashes)
    if not path.is_file() and parts[0] == "AHB_SELF_REFINE_REFLEXION_EXT139_CROSS_MODEL_V1":
        # This optional workspace was absent in the migrated archive.
        require(item["method"] in ("SELF_REFINE", "REFLEXION")
                and item["model"] in ("deepseek-v4-pro", "qwen3.8-max-0902"))
        return "ledger", None
    if path.name == "result.json":
        return result_record(json.loads(pinned(path, hashes[key])), item)
    if item["model"] == "qwen3.8-max-0902":
        return qwen(path, pinned(path, hashes[key]), item)
    require(item["model"] == "deepseek-v4-pro" and path.name == "scientific_evidence.jsonl")
    if key not in science:
        rows = list(map(json.loads, pinned(path, hashes[key]).splitlines()))
        science[key] = {r["task_id"]: r for r in rows}
        require(len(rows) == len(science[key]) == gpqa.N)
    result = science[key][item["task_id"]]
    require(result["scientifically_complete"] and result["method"] == item["method"])
    answer = result["prediction"]
    return ("empty" if answer is None else "choice"), answer


def extract(root):
    ids, labels = cohort(root)
    base = root / SUMMARY
    hashes = json.loads(pinned(base / "SOURCE_HASH_AND_RECONCILIATION.json", HASHES_SHA,
                               bom=True))["source_sha256"]
    ledger = pinned(base / "TASK_METHOD_RESULTS.csv", LEDGER_SHA, bom=True)
    records, science = [], {}
    for r in csv.DictReader(ledger.splitlines()):
        if r["model"] not in gpqa.ENDPOINTS:
            continue  # The additional sensitivity endpoint did not run all four methods.
        index = int(r["index"])
        require(1 <= index <= gpqa.N and r["task_id"] == ids[index - 1]
                and (r["task_pass"] == "True") == (r["status"] == "PASS"))
        source, choice = evidence(root, r, hashes, science)
        records.append(dict(window=index, endpoint=gpqa.ENDPOINTS[r["model"]],
                            method=gpqa.METHODS[r["method"]], archived=r["status"].lower(),
                            source=source, choice=choice))
    groups = gpqa.audit(records, labels)
    gpqa.check(groups)
    return records, labels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Original GPQA workspace collection")
    parser.add_argument("--output", type=Path, required=True, help="Private directory outside the source tree")
    args = parser.parse_args()
    root = args.source.resolve(strict=True)
    out = args.output.resolve()
    if out.is_relative_to(REPO) or out.is_relative_to(root):
        raise ValueError("Keep private data separate from the repository and original workspaces")
    records, labels = extract(root)
    out.mkdir(exist_ok=True, parents=True)
    if any((out / n).is_symlink() for n in ("continuations.jsonl", "labels.json")):
        raise ValueError("Refusing a symlinked archive file")
    with (out / "continuations.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for record in records:
            stream.write(json.dumps(record, sort_keys=True) + "\n")
    (out / "labels.json").write_text(json.dumps(labels) + "\n", encoding="utf-8")
    gpqa.report(gpqa.replay(out))


if __name__ == "__main__":
    main()
