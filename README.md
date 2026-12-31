# MSCR

Python 3.12, SQLite FTS5 and JSON. Run `python -B reproduce.py` for an offline CDQ, ETAC and Harness test.

## Paper experiments

Use a full Git clone. `prepare.py` reads [pinned sources](https://github.com/CSUFUNLAB/MSCR/tree/c54e8b7a4b3209b01cff5f24b316d0a53c441ed5) from local history for candidate generation, baselines, datasets, grading and runners. For ZIP or shallow checkouts, add `--repo PATH_TO_FULL_CLONE`.

```sh
python -B prepare.py ../study
cd ../study
python -B run_suite.py --input ../MSCR_frozen --output ../results --workers 4
python -B tools/check_suite.py ../results
```

Replay checks 24 outputs and requires authorized inputs, including archived decisions and scores. [Fresh inference](https://github.com/CSUFUNLAB/MSCR/blob/c54e8b7a4b3209b01cff5f24b316d0a53c441ed5/README.md#fresh-inference-from-source-datasets) uses the study folder. Dialogue settings use per-window seeds, temperature 0.8, top-p 0.95 and top-k 20.
