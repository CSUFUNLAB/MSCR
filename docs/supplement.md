# Historical parameter-submission experiment

Tables 26 and 27 use 2,992 windows in which the tool acknowledges a
submitted argument vector. Each of the two steps must match the hidden
reference fields after trimming whitespace and converting text to lowercase.
There is no object-level result set against which to validate a selection.
Keep these windows separate from the 7,075 record-set windows.

## Rebuild from original datasets

From the repository root, run the first command below to list the 126
required files, their destination paths under RAW, source URLs and SHA-256
digests. Obtain those files under the respective dataset terms. The tool
does not download or execute third-party code. The KVRET and STAR archive
URLs use upstream branch names. They can move. Only files matching the
published digests pass validation. The STAR ZIP used here carries upstream
revision `3058975092cdd09798e4a3a9e4ae135755824545`.

```sh
python tools/prepare_parameters.py --list
python tools/prepare_parameters.py --source RAW --output PREP
```

The fixed selection is in `data_splits/parameters.csv`. Each row records
a source shard, zero-based dialogue index, two zero-based event indices,
the historical SGD group where applicable and a digest of the reconstructed
public task and hidden labels. The SGD group preserves the original key
used for sampling seeds. Read the source split from the shard path since
some training dialogues were assigned to project holdouts. Indices for
BiToD and CrossWOZ use records sorted by their source keys. STAR uses
sorted dialogue archive paths. Other datasets follow their JSON array
order. The script checks every input hash, rebuilds each pair from its
source records, validates each window digest, and writes 2,992 tasks and
separate labels. It does not require previous project splits, transcripts,
model outputs or evaluation results.

| Source | Windows | Parameters extracted for each step |
| --- | ---: | --- |
| SGD | 2,382 | Categorical user-state slots or arguments of the system's service call, with the corresponding service schema |
| M2M | 246 | Active movie or restaurant constraints in each annotated dialogue state |
| Taskmaster-3 | 173 | Movie service call arguments and their declared ontology |
| KVRET | 93 | Schedule constraints where the dialogue provided no matching database rows |
| STAR | 90 | Scalar equality constraints from API query events |
| BiToD | 7 | Booking query arguments with a field inventory from validation data |
| CrossWOZ | 1 | Active system query constraints excluding returned object identifiers |

These are historical windows selected in earlier studies. The manifest fixes
that selection, including the two event positions, before any new model calls.
The table does not measure performance on the complete public benchmarks.
The two smallest groups are particularly unsuitable for generalization claims.

## Run new local inference

Install the package or put `src` on `PYTHONPATH`. Use Python 3.12 without
optimization and a local llama.cpp-compatible server. The model alias
controls the request name and sampling seeds. Change both the served weights
and alias to test another model. The following single-window example runs
the five methods that do not use external controllers.

```sh
python -m mscr.experiments.parameter_fresh --input PREP --output OUT_SMALL --server http://127.0.0.1:18981/v1 --model qwen --methods MSCR Direct Full Reflexion Self-Refine --limit 1
```

For all nine methods, prepare the pinned controller projects as in the main
[README](../README.md). Then supply the project root containing the three
checkouts. Both commands require unused output directories.

```sh
python tools/controllers.py ../upstream
python -m mscr.experiments.parameter_fresh --input PREP --output OUT --server http://127.0.0.1:18981/v1 --model qwen --controllers ../upstream
```

One pair of new initial calls creates a common checkpoint for all methods
on each window. Each recovery policy runs on its own transaction. The
runner reads the hidden reference file after generating all selected
attempts. It can also consume the private supplement directory directly,
ignoring any cached responses and checkpoints. A fresh run has its own
initial-failure denominator and can yield different results. The limit
option uses the first windows in file order and is intended for smoke tests.

The three CSVs below use the same definitions for both run modes. The
source table is produced only if MSCR runs. Fresh inference also saves
`run.json` and `calls.private.jsonl.gz` with seeds, replies and token usage.
The first two calls per window create the checkpoint. Recovery totals exclude
those two calls and include all review and verification calls. Keep raw
datasets, prepared tasks, references and call logs outside the public repository.

## Offline replay

Use Python 3.12 with the package installed, or add `src` to `PYTHONPATH`.
Set `PYTHONHASHSEED=0` before launching Python. Use the private supplement
directory as the input.

```bash
python -m mscr.experiments.supplement --input PRIVATE/supplement --output results/parameters
```

The runner starts with the frozen checkpoints and controller responses.
It regenerates MSCR with the original phase 58 argument reconciliation and
checks both submissions against the live acknowledgement service. The
service computes a receipt from the submitted arguments, operation and
provider version. It contains no reference answers. Direct and Full use the
same original request builders. The remaining comparison methods consume
saved controller responses through the shared dialogue adapter. No external
model endpoint or upstream checkout is contacted.

All nine methods run on the same checkpoints. Each publication attempt
uses a new SQLite workspace with the historical schema, binding and
argument validity checks. A failed check rolls back the transaction. When
`parameter_checks.json.gz` is present, the replay compares the proposed
arguments, invalid flags, commit decision, call count and token usage with
the original per-attempt digest. Hidden target arguments from
`parameter_reference.json.gz` are opened only after all attempts complete.

| Output | Interpretation |
| --- | --- |
| `parameter.csv` | Table 26 totals for all nine methods. Divide tokens by the window count for average cost. |
| `parameter_sources.csv` | Table 27 partitions the MSCR totals by dataset. |
| `parameter_trials.csv` | Per-window outcomes, including the number of model calls. Keep this file private. |

Recovery counts successful publications among initially failed windows.
Harm counts initially correct windows with a committed incorrect proposal.
Rollback counts initially correct windows where publication was withheld.
Thus the number of passes is the initially correct count plus fixes, minus
harm and rollback. The two SupervisorAgent variants use the abbreviations
SA-D and SA-A in the aggregate tables.

## Archive maintenance

The author-side migration command requires the original trusted research
tree. It writes model replies, public inputs and procedure fingerprints to
a private directory, with reference labels in a separate file.

```bash
python tools/export_supplement.py --archive RESEARCH --output PRIVATE/supplement
```
