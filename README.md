# MSCR

## Offline self-test

Use Python 3.12 with SQLite FTS5 and JSON enabled. From the repository root run

```sh
python -B reproduce.py
```

This synthetic test needs no model, dataset or network. It exercises CDQ, ETAC and the Harness. Both the original order and a valid reordering should commit. Four other attempts reach the same target fields but must roll back. They temporarily overwrite protected state, read a stale parent, omit a consumer record or introduce an extra result. A final `PASS` confirms the checks.

## Prepare the paper experiments

Install Git. Choose one command below and use a new destination outside the checkout. The script combines the current MSCR code with [pinned sources](https://github.com/CSUFUNLAB/MSCR/tree/c54e8b7a4b3209b01cff5f24b316d0a53c441ed5) for candidate generation, baselines, data preparation, grading and runners.

```sh
# Full clone, offline
python -B prepare.py ../study
# ZIP or shallow clone, using another local full clone
python -B prepare.py ../study --repo PATH_TO_FULL_CLONE
# ZIP or shallow clone, with network access
python -B prepare.py ../study --fetch
```

`--fetch` retrieves the pinned Git commit in a temporary directory. It leaves the checkout unchanged. All three paths use the same revision. Model weights, datasets and private responses are separate.

## Replay frozen responses

Place an authorized, extracted input bundle at `../MSCR_frozen` and use an empty results directory. The public repository excludes the bundle. Replay uses archived decisions and scores. The checker compares 24 generated files with their reference hashes.

```sh
cd ../study
python -B run_suite.py --input ../MSCR_frozen --output ../results --workers 4
python -B tools/check_suite.py ../results
```

## Fresh inference

From the study folder, run `python -B tools/prepare_data.py --list-urls` to review dataset sources. Follow the [data preparation and local inference instructions](https://github.com/CSUFUNLAB/MSCR/blob/c54e8b7a4b3209b01cff5f24b316d0a53c441ed5/README.md#fresh-inference-from-source-datasets) for model setup and baseline controllers. Dialogue runs use per-window seeds, temperature 0.8, top-p 0.95 and top-k 20. New generations can differ from the frozen replay.
