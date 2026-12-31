# Rebuilding Table 22 from dialogue runs

Run this from the repository root after generating the per-window dialogue results. Replace `runs/dialogue` with the directory containing `held.csv`, `hist.csv`, `rebuild.csv` and `extra.csv`.

```sh
python tools/paired_from_runs.py --input runs/dialogue --output runs/paired --check --intervals
```

The script joins methods by window key and checks the source, model, checkpoint and initial outcomes. Duplicate or missing method rows for a selected window cause an error. The optional `--check` verifies both output fingerprints. Omit `--intervals` to run with the Python standard library alone.

* `distribution.csv` counts paired score differences within each dataset. Recovery (`fix`) uses the 4,165 initially failed windows. Harm (`harm`) counts incorrect releases among the 2,910 initially correct windows and excludes rollbacks from the numerator. Two-step success (`matched`) uses all 7,075 windows. A positive difference favors the first method for recovery and success. A negative difference favors it for harm.
* `pairs.csv` counts MSCR-only recoveries, ties and SA-D-only recoveries on initial failures. The sensitivity analysis excludes the development cohort (`hist`).
* `intervals.csv` requires NumPy. It reports percentage-point differences and percentile 95% intervals from 20,000 paired bootstrap draws stratified by dataset. The main draws use seed 81081 and retain three supplementary factorial contrasts in the original draw order. The sensitivity analysis uses seed 82017.
