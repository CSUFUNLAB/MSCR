# Frozen two-query dialogue experiments

The replay path contains the proposal generator, read-only service adapters,
physical publication host and paired process interventions. It consumes a
separate private archive of checkpoints and original model replies. No model
weights, endpoint or credentials are needed for replay. To provide a live
model instead, see [the candidate API](candidate.md).

## Run the replay

From the repository root, install the package or add `src` to `PYTHONPATH`.
Use Python 3.12, enable assertions and set `PYTHONHASHSEED=0` before starting
Python. Replace `PRIVATE/dialogue` with the extracted private directory.

```bash
python -m mscr.experiments.dialogue PRIVATE/dialogue
python -m mscr.experiments.controls --input PRIVATE/dialogue --output results/controls
```

For a shorter test, append `--cohort held` to the first command. The replay
runs both stages on the original checkpoints. Each stage rebuilds its
system and user prompts, output grammar and token cap. It must match the
frozen request fingerprint before parsing the corresponding model reply.
An unmatched request stops execution. Replaying a saved response measures
the behavior of that recorded draw and provides no fresh sampling evidence.

The four cohorts contain 300, 2,020, 4,325 and 430 record-set windows
(`held`, `hist`, `rebuild` and `extra`, respectively). Each window has the
same five [candidate variants](candidate.md). With the optional packet
checks present, the release validation matched all 35,375 packet digests.

## Archive layout

All paths below are relative to `PRIVATE/dialogue`.

| Path | Content and use |
| --- | --- |
| `tasks/{cohort}.jsonl.gz` | Public conversation, original checkpoint, model metadata, candidate calls and raw replies. Each arm references its calls in order. |
| `services/{cohort}.json.gz` | Versioned source tables, operation schemas, labels, links, aliases and role consensus. The extra cohort has a per-window service. |
| `checks/{cohort}.json.gz` | Optional expected packet hashes used after generation. |
| `reference/{cohort}.json.gz` | Hidden target arguments loaded only for scoring, exported with the comparison inputs. |
| `controls/tasks.jsonl.gz` | The 120 additional checkpoints with the full candidate policy, sharing the rebuilt service. |
| `controls/reference.json.gz` | Separate task targets for those 120 windows. |
| `controls/checks.json.gz` | Optional packet hashes for those 120 windows. |

The service adapters compute results from projected database rows. They
support exact filters, list membership, case-normalized lookup, numeric
bounds, substring search and the directed predicate queries used by the
reference services. Result identifiers, visible order and versions are
recomputed. The filters are specific to the exposed service contract.
Candidate decisions do not use a dataset name, task key or reference label.

The standalone API exposes the full pre-publication packet and its cost.

```python
from mscr.experiments import dialogue

for row in dialogue.rows("PRIVATE/dialogue", "held"):
    ctx = dialogue.build(row)
    catalog, world, aliases = ctx
    p = dialogue.generate(row, arm="MSCR", context=ctx)
    calls = len(p["bills"])
    tokens = sum(b["tokens"] for b in p["bills"])
    reads = sum(p["trace"][s]["requests"] for s in "ab")
```

Calls and tokens reflect the two recorded candidate-stage model invocations.
The read counter records the candidate trace, separate from publication
and independent verification queries.

## Process interventions

The controller ranks each dataset's keys with the original fixed hash and
selects the first 32 from each of eight datasets. These 256 historical
windows plus 120 additional windows form the original intervention group.
The remaining 6,819 historical windows form the extension group. Interventions
are attempted on every eligible window before any evaluation labels are
opened. Only windows that initially failed and then passed both task steps
with a published repair enter the intervention tables.

Every intervention is performed twice on fresh SQLite transactions from the
same checkpoint. The full and reduced hosts must have identical physical
writes, reads and scope choices. The independent auditor judges the captured
attempt before any rollback. Within-turn independent writes may commute.
Consumer ID order may differ when multiplicities and the service version
agree. The strict comparator instead requires the exact original order.

- `audit_levels.csv` counts invalid attempts admitted and valid attempts
  rejected as successive checks are enabled.
- `conditions.csv` splits outcomes by intervention, including duplicate writes,
  stale caches with or without membership changes and legal permutations.
- `evidence.csv` records per-attempt outcomes and transaction digests.
- `summary.json` reports the window counts, paired calls and scored trials.

During release validation, 78 original and 1,485 extension windows qualified.
The replay matched all 5,571 historical trial rows on the 23 emitted fields,
including transaction digests. All 400 and 1,980 controlled violations were
rejected and rolled back. All 63 and 1,239 effective legal reorderings passed.
These controlled tests assess detection. Deployment incident rates
remain unknown.

## Archive migration for maintainers

These commands require the original project tree and its trusted local
dependencies. They are unnecessary when the private archive is available.
Store all exported data **outside** the Git working tree. The archive
contains licensed records and raw model outputs.

```bash
python tools/export_dialogue.py --source RESEARCH --output PRIVATE/dialogue
python tools/export_controls.py --source RESEARCH --output PRIVATE/dialogue
python tools/export_comparisons.py --archive RESEARCH --output PRIVATE/dialogue
```

Here `RESEARCH` is the original research directory containing the phase
folders. The exporter also reads its sibling output directory to recover the
historical display names. It validates raw reply files against the original
seals and omits machine paths. The portable runtime only opens the files in
the extracted archive.
