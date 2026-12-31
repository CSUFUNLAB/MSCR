"""Offline GPQA continuation audit, with evidence coverage reported per method."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


ENDPOINTS = {
    "deepseek-v4-pro": "DeepSeek-v4-pro",
    "qwen3.8-max-0902": "Qwen3.8-max",
    "gpt-5.6-sol": "GPT-5.6-Sol",
    "claude-opus-4-8": "Claude Opus 4.8",
}
METHODS = {"MSCR": "MSCR", "DOVER_SB": "DoVer", "SELF_REFINE": "Self-Refine",
           "REFLEXION": "Reflexion"}
LETTERS = ("A", "B", "C", "D")
ERRORS = ("invalid_output", "method_output_invalid", "provider_invalid")
STATUSES = ("pass", "fail", *ERRORS)
GROUPS = tuple((e, m) for e in ENDPOINTS.values() for m in METHODS.values())
OPTIONAL = {(e, m) for e in ("DeepSeek-v4-pro", "Qwen3.8-max")
            for m in ("Self-Refine", "Reflexion")}
N = 139
STATUS_DIGEST = "eb5501ec073fd9a9dbefee0d542ff28a9595294a28380439ff4496e4008f621a"


def grade(record, expected):
    """Return the outcome and what could be independently checked."""
    observed = record["archived"]
    source = record["source"]
    answer = record["choice"]
    if observed not in STATUSES or expected not in LETTERS:
        raise ValueError("Invalid GPQA outcome or label")
    if source == "choice":
        if answer not in LETTERS:
            raise ValueError("Invalid choice")
        status = "pass" if answer == expected else "fail"
        tier = "regraded"
    elif answer is not None:
        raise ValueError("Only a choice may contain an answer")
    elif source == "ledger":
        return observed, "ledger"
    elif source == "empty":
        # The historical DeepSeek evaluator counted a missing parsed answer as a failure.
        status, tier = "fail", "terminal"
    elif source in ERRORS:
        status, tier = source, "terminal"
    else:
        raise ValueError("Unknown GPQA evidence source")
    if status != observed:
        raise ValueError("Independent score differs from the archived outcome")
    return status, tier


def audit(records, labels):
    """Check pairing by the original cohort position across all sixteen cells."""
    if not isinstance(labels, list) or len(labels) != N or any(x not in LETTERS for x in labels):
        raise ValueError("Expected one official choice per window")
    groups = {group: Counter() for group in GROUPS}
    seen = set()
    for r in records:
        group = (r["endpoint"], r["method"])
        index = r["window"]
        if type(index) is not int or not 1 <= index <= N or group not in groups:
            raise ValueError("Unexpected window or method")
        if (group, index) in seen:
            raise ValueError("Duplicate window in a method group")
        if r["source"] == "ledger" and group not in OPTIONAL:
            raise ValueError("Missing original GPQA evidence")
        seen.add((group, index))
        status, tier = grade(r, labels[index - 1])
        groups[group][status] += 1
        groups[group][tier] += 1
    if len(seen) != N * len(groups):
        raise ValueError("Incomplete paired panel")
    return groups


def check(groups):
    rows = sorted([e, m, *(counts[key] for key in STATUSES)] for (e, m), counts in groups.items())
    encoded = json.dumps(rows, separators=(",", ":")).encode()
    if hashlib.sha256(encoded).hexdigest() != STATUS_DIGEST:
        raise ValueError("GPQA status fingerprint mismatch")


def replay(directory):
    root = Path(directory)
    labels = json.loads((root / "labels.json").read_bytes())
    with (root / "continuations.jsonl").open(encoding="utf-8") as stream:
        return audit(map(json.loads, stream), labels)


def report(groups):
    print("Endpoint\tMethod\tPassed\tN\tRegraded\tTerminal\tLedger-only")
    for group, r in groups.items():
        print(*group, r["pass"], N, r["regraded"], r["terminal"], r["ledger"], sep="\t")
    gain = sum(groups[e, "MSCR"]["pass"] - groups[e, "DoVer"]["pass"]
               for e in ENDPOINTS.values()) / (len(ENDPOINTS) * N)
    print(f"Mean MSCR advantage over DoVer in percentage points {100 * gain:.2f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--check", action="store_true", help="Compare all grouped statuses to Table 31")
    args = parser.parse_args()
    groups = replay(args.archive)
    if args.check:
        check(groups)
    report(groups)


if __name__ == "__main__":
    main()
