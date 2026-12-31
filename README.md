# MSCR | Selective recovery in multi-agent workflows

Python 3.12, SQLite FTS5 and JSON. Keep assertions enabled.

```sh
python -B reproduce.py
```

This offline test uses a synthetic proposal. It exercises CDQ, inherited fields, rollback, the independent audit and ETAC. It uses no model or stored results.

## Paper experiments

The checkout contains the scope solver, search, Harness, auditor, candidate interface and model/controller pins. Full experiments also require the [pinned benchmark sources](https://github.com/CSUFUNLAB/MSCR/tree/c54e8b7a4b3209b01cff5f24b316d0a53c441ed5). They provide candidate generation internals, baseline adapters, preprocessing, splits, grading and the suite driver. Use a full Git clone with history.

```sh
git clone https://github.com/CSUFUNLAB/MSCR.git
cd MSCR
python -B prepare.py ../study
cd ../study
python -B run_suite.py --input ../MSCR_frozen --output ../results --workers 4
python -B tools/check_suite.py ../results
```

Use a new study folder. Preparation combines the checked-out modules with the pinned sources from local Git history. For a ZIP or shallow checkout add `--repo PATH_TO_FULL_CLONE` to preparation. Exact replay requires separately authorized frozen inputs. Check all 24 outputs across eight stages. Some external decisions and scores are archived.

For new inference use the [pinned setup](https://github.com/CSUFUNLAB/MSCR/blob/c54e8b7a4b3209b01cff5f24b316d0a53c441ed5/README.md#fresh-inference-from-source-datasets) from the study folder. Dialogue comparisons use per-window seeds, temperature 0.8, top-p 0.95 and top-k 20. New answers may differ. Keep inputs, tokens and outputs outside Git.
