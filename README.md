# MSCR | Selective recovery in multi-agent workflows

Use Python 3.12 with assertions, SQLite FTS5 and JSON. Run `python -B reproduce.py` for synthetic offline checks of CDQ, ETAC, rollback and the independent audit.

## Paper experiments

Use a full clone. `prepare.py` combines this checkout with [pinned sources](https://github.com/CSUFUNLAB/MSCR/tree/c54e8b7a4b3209b01cff5f24b316d0a53c441ed5) from local Git history for candidate generation, baselines, data preparation, splits, scoring and the suite driver. ZIP or shallow checkouts need `--repo PATH_TO_FULL_CLONE`.

```sh
git clone https://github.com/CSUFUNLAB/MSCR.git
cd MSCR
python -B prepare.py ../study
cd ../study
python -B run_suite.py --input ../MSCR_frozen --output ../results --workers 4
python -B tools/check_suite.py ../results
```

Use fresh directories. Exact replay checks 24 outputs across eight stages and needs separately authorized inputs, including archived decisions and scores. Keep inputs and keys outside Git.

For [new inference](https://github.com/CSUFUNLAB/MSCR/blob/c54e8b7a4b3209b01cff5f24b316d0a53c441ed5/README.md#fresh-inference-from-source-datasets) use the study directory. Dialogue runs use per-window seeds, temperature 0.8, top-p 0.95 and top-k 20. Results may vary.
