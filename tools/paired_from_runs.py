"""Build Table 22's paired distributions directly from per-window replay outputs."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
import csv
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "data_splits" / "study_outputs.json"
FILES = ("held", "hist", "rebuild", "extra")
SCORES = ("fix", "harm", "matched")
# Order is part of the archived bootstrap protocol. Include the three supplementary
# factorial contrasts even when reporting only the six comparisons in Table 22.
CONTRASTS = (
    ("MSCR", "no_AB_refine"), ("MSCR", "no_role"), ("MSCR", "no_refine_role"),
    ("MSCR", "no_AB_guard"), ("no_AB_refine", "no_refine_role"),
    ("no_role", "no_refine_role"), ("interaction", "no_refine_role"),
    ("MSCR", "SupervisorAgent"), ("MSCR", "DoVer"),
)
ARMS = set().union(*CONTRASTS) - {"interaction"}


def load(folder):
    """Each window must have a unique key, one common start and one row per selected arm."""
    metadata, outcomes = {}, defaultdict(dict)
    for source in FILES:
        with (folder / (source + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                arm = row["arm"]
                if arm not in ARMS:
                    continue
                key = row["key"]
                meta = tuple(row[name] for name in (
                    "dataset", "source", "model", "start", "initial_a", "initial_b", "initial"))
                if not key or source != row["source"] or metadata.setdefault(key, meta) != meta:
                    raise ValueError("Mismatched window identity or starting checkpoint")
                if arm in outcomes[key]:
                    raise ValueError("Duplicate window and method")
                fields = ("initial_a", "initial_b", "initial", "failed", "release",
                          "matched", "fix", "harm", "rollback")
                a, b, good, bad, release, match, fix, harm, rollback = (int(row[k]) for k in fields)
                if any(row[k] not in ("0", "1") for k in fields) or (
                    good != a*b or good + bad != 1 or match > release or fix != bad*match
                    or harm != good*(release-match) or rollback != good*(1-release)
                ):
                    raise ValueError("Inconsistent window outcomes")
                outcomes[key][arm] = (fix, harm, match)
    if not outcomes or any(set(arms) != ARMS for arms in outcomes.values()):
        raise ValueError("Missing contrast arms or no windows")
    return metadata, outcomes


def summarize(folder):
    metadata, outcomes = load(folder)
    bins = Counter()
    pair = defaultdict(Counter)
    for key, arms in outcomes.items():
        dataset, source, *_, initial = metadata[key]
        selected = (0, 2) if initial == "0" else (1, 2)
        for i in selected:
            for left, right in CONTRASTS:
                if left == "interaction":
                    diff = (arms["MSCR"][i] - arms["no_AB_refine"][i]
                            - arms["no_role"][i] + arms["no_refine_role"][i])
                else:
                    diff = arms[left][i] - arms[right][i]
                bins[left, right, SCORES[i], dataset, diff] += 1
        if initial == "0":
            delta = arms["MSCR"][0] - arms["SupervisorAgent"][0]
            pair["all", dataset][delta] += 1
            if source != "hist":
                pair["exclude_development", dataset][delta] += 1

    distribution = []
    for left, right in CONTRASTS:
        for metric in SCORES:
            strata = sorted((ds, diff, n) for (a, b, field, ds, diff), n in bins.items()
                            if (a, b, field) == (left, right, metric))
            for ds, diff, n in strata:
                distribution.append(dict(contrast=f"{left} vs {right}", score=metric,
                                         dataset=ds, diff=diff, count=n))
    pairs = [dict(subset=subset, dataset=ds, mscr_only=c[1], ties=c[0], sa_d_only=c[-1])
             for (subset, ds), c in sorted(pair.items())]
    return distribution, pairs


def bootstrap(distribution, pairs):
    """Use the original NumPy draw order and seeds. Units are percentage points."""
    import numpy as np

    blocks = defaultdict(lambda: defaultdict(list))
    for r in distribution:
        blocks[r["contrast"], r["score"]][r["dataset"]].append((r["diff"], r["count"]))
    rng = np.random.default_rng(81081)
    output = []

    def emit(subset, label, metric, net, n, diffs):
        lo, hi = np.quantile(100 * diffs / n, [.025, .975])
        output.append(dict(subset=subset, contrast=label, score=metric, n=n, net=int(net),
                           difference_pp=f"{100*net/n:.2f}", lower_pp=f"{lo:.2f}", upper_pp=f"{hi:.2f}"))

    for (label, metric), strata in blocks.items():
        sim = np.zeros(20000, dtype=np.int64)
        total = net = 0
        for ds, counts in sorted(strata.items()):
            values, ns = np.array(counts).T
            n = int(sum(ns))
            sim += rng.multinomial(n, ns/n, size=len(sim)) @ values
            total += n
            net += ns @ values
        emit("all", label, metric, net, total, sim)

    rng = np.random.default_rng(82017)
    sim = np.zeros(20000, dtype=np.int64)
    total = net = 0
    for row in pairs:
        if row["subset"] != "exclude_development":
            continue
        ns = np.array([row["mscr_only"], row["ties"], row["sa_d_only"]])
        n = int(sum(ns))
        draws = rng.multinomial(n, ns/n, size=len(sim))
        sim += draws[:, 0] - draws[:, 2]
        total += n
        net += ns[0] - ns[2]
    if total:
        emit("exclude_development", "MSCR vs SupervisorAgent", "fix", net, total, sim)
    return output


def write(path, records):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Folder with all four dialogue run CSVs")
    parser.add_argument("--output", type=Path, required=True, help="New output folder")
    parser.add_argument("--check", action="store_true", help="Check both output fingerprints")
    parser.add_argument("--intervals", action="store_true", help="Also sample 95 percent intervals with NumPy")
    args = parser.parse_args()
    if any((args.output / name).exists() for name in ("distribution.csv","pairs.csv","intervals.csv")):
        parser.error("Use a fresh output directory")
    distribution, pairs = summarize(args.input)
    args.output.mkdir(parents=True, exist_ok=True)
    write(args.output / "distribution.csv", distribution)
    write(args.output / "pairs.csv", pairs)
    if args.check:
        hashes = json.loads(MANIFEST.read_bytes())
        for name in ("distribution.csv", "pairs.csv"):
            if hashlib.sha256((args.output / name).read_bytes()).hexdigest() != hashes["paired/" + name]:
                raise SystemExit(name + " differs from the reference fingerprint")
        print("Both paired outputs verified.")
    if args.intervals:
        write(args.output / "intervals.csv", bootstrap(distribution, pairs))
    print(f"Wrote {len(distribution)} distribution rows and {len(pairs)} sensitivity rows.")


if __name__ == "__main__":
    main()
