# MSCR | Selective recovery in multi-agent workflows

[中文说明](README.zh-CN.md) · [Data preparation](docs/datasets.md) · [Experiment map](docs/version.md)

This source release includes the MSCR implementation, comparison policies, ablations, data preparation, replay, and independent execution checks. The two CSV files in `data_splits/` describe how to select and assign windows from separately obtained datasets. Expected output fingerprints are provided for exact replay. The repository excludes task text, scoring labels, model responses, model weights, research logs and precomputed result tables.

## Quick check

Run from a source checkout with CPython 3.12 and SQLite with FTS5 and JSON support. The synthetic checks and demo use the standard library and do not call a model.

~~~sh
python -B -X utf8 reproduce.py --verify
~~~

The demo executes a recovery transaction and prints the proposed filters and physical writes. To use the additional module commands in `docs/`, put `src` on `PYTHONPATH` or install an editable copy with `python -m pip install -e .`. Leave assertions enabled. Keep all downloaded inputs and run outputs outside the checkout.

## Replaying an existing experiment

For an exact historical replay, supply a separately authorized input directory. Replace `../MSCR_frozen` with that directory and use a fresh output folder. External controller judgments and some official scores come from the archive. GPQA records without original answers are only audited at the status level.

~~~sh
python -B -X utf8 run_suite.py --input ../MSCR_frozen --output ../results --workers 4
python -B -X utf8 tools/check_suite.py ../results
~~~

For a small replay of just the first two windows, run

~~~sh
python -B -X utf8 run_experiment.py replay --input ../MSCR_frozen/dialogue --output ../smoke --rebuild-start --cohort held --limit 2 --ablations --subsets
~~~

The suite reruns queries, reconstructs proposals and applies policies on isolated SQLite branches. The stage summaries go under the output folder. For the primary experiment see `dialogue/summary.csv`. The table can also be generated with new model calls as described below.

By default the review bridge reuses archived decisions from three external controller projects. To rerun their selected routines as well, obtain their pinned sources and pass `--controllers`. Reflexion and Self-Refine are prompt adaptations. SA-D and SA-A denote the on-demand and always-on SupervisorAgent settings. All comparisons use a shared two-step adapter. They do not reproduce the original projects' entire benchmark setups.

```sh
python tools/controllers.py ../upstream --fetch
python tools/controllers.py ../upstream
python -B run_suite.py --input ../MSCR_frozen --output ../strict --only dialogue --raw ../inputs --controllers ../upstream --workers 4
```

The last command expects the 47 files below. The controller loader checks every source file against [pinned hashes](src/mscr/experiments/pins.py) before use. It dispatches the pinned routines in a child process with a local response adapter. Inspect [the worker](src/mscr/experiments/upstream_worker.py) for the exact interfaces and substitutions.

### Fresh inference from source datasets

Check source access terms first. `--fetch` requests missing files from recorded URLs. Existing files are verified and preserved. An inaccessible URL or hash change requires an authorized copy matching `tools/prepare_data.py --list-files`. The release was tested against local source files. Availability of every remote URL has not been rechecked.

```sh
python tools/prepare_data.py --list-urls
python tools/fetch_data.py ../inputs --fetch
python tools/prepare_data.py --raw ../inputs --out ../prepared
python tools/controllers.py ../upstream --fetch
```

For a small first run, use `python tools/prepare_data.py --raw ../inputs --out ../tiny --dataset CamRest676 --limit 1`. Start a local llama.cpp server with a compatible model and grammar support. Replace the model path with your file.

```sh
llama-server -m /path/to/Qwen3-4B-Instruct-2507-Q4_K_M.gguf --alias qwen --host 127.0.0.1 --port 18981 -c 8192 -np 1 -ngl 99 -fa on -ctk q8_0 -ctv q8_0 --no-webui
```

In a second shell run

```sh
python -B run_experiment.py live --input ../tiny --output ../fresh-small --controllers ../upstream --server qwen=http://127.0.0.1:18981/v1 --force-model qwen --ablations --subsets
```

`--force-model` assigns the same model to the initial and recovery calls. For the recorded model rotation, start one server for each alias and omit the override. Use the filenames and SHA-256 hashes in [pins.py](src/mscr/experiments/pins.py). Live inference is restricted to literal loopback HTTP endpoints. A local server key may be supplied in `MSCR_LOCAL_TOKEN`. Never commit keys, generated ledgers or prepared data.

```sh
python -B run_experiment.py live --input ../prepared --output ../fresh --controllers ../upstream --server qwen=http://127.0.0.1:18981/v1 --server phi=http://127.0.0.1:18982/v1 --server large=http://127.0.0.1:18983/v1 --ablations --subsets
```

Use `--methods MSCR Direct Full Reflexion Self-Refine` for a run without the external controllers. Fresh calls use the scheduled per-window seeds. A different backend, quantization or execution environment can change responses. The paper's exact-result checks apply to frozen replay. A new run always uses its own initial failure denominator. For open QA, see [local evidence retrieval](docs/retrieval.md).

### Additional entry points

Run `python tools/check_suite.py ../results` after frozen replay to compare all 24 study outputs. If you ran separate stage groups, supply their folders together, for example `python tools/check_suite.py ../main ../other`. Timing files and live outputs are excluded.

- [Parameter submission](docs/supplement.md) rebuilds 2,992 windows from seven sources. `python tools/fetch_data.py ../parameter-inputs --parameters --fetch` obtains missing files where available. The fresh run calls the old parameter protocol for all nine policies.
- [GAIA and AssistantBench batches](docs/open_dataset.md) accept authorized benchmark metadata and local evidence. The corpus and document extraction are part of a new experiment.
- [TeamBench live files](docs/files_live.md) extracts the clean task inputs from an authorized TeamBench bundle and regenerates the model outputs locally.
- [GPQA evidence coverage](docs/gpqa.md) identifies the answer records that can be independently graded. The original closed-model responses cannot all be regenerated.
