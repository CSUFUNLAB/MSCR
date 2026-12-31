# Building the eight dialogue datasets

This path constructs the published two-query windows from local source data.
It requires Python 3.12 and the source checkout. No model server is needed for
the build. Keep source data, visible dialogue prefixes, scoring labels and
model replies outside the repository. Obtain the inputs under their respective
terms. The release contains numeric split coordinates and file checksums.

## Prepare local inputs

Run the following from the repository root. The first command prints the source
locations and required local names. The second prints the expected SHA-256 for
each file. The URLs come from the original acquisition records. Source hosts may
change, so the file digests determine compatibility.

```sh
python tools/prepare_data.py --list-urls
python tools/prepare_data.py --list-files
```

Place the 47 unchanged files at those relative paths beneath a local folder such
as `../inputs`. Preserve ZIP and TAR archives. Keep JSON byte-for-byte identical,
including line endings. The loader checks each referenced file before parsing.
It reads data members directly from archives and opens the DSTC2 database
read-only. The BiToD reader supports the BSON types present in the pinned files.

| Public source | Version and local layout | Windows |
| --- | --- | ---: |
| [MultiWOZ 2.2](https://github.com/budzianowski/multiwoz/tree/fe0c8e65cfcd8462bd33c86e35f21addc84ca82b) | Under `MultiWOZ`, retain the 21 dialogue files under `data/MultiWOZ_2.2` and train, hotel and restaurant tables under `db`. | 3,606 |
| [CamRest676](https://doi.org/10.17863/CAM.6142) | Save the Cambridge archive as `CamRest676/CamRest676.zip`. | 676 |
| [KVRET](https://github.com/ConvLab/ConvLab-3/tree/master/data/unified_datasets/kvret) | Save ConvLab-3 `data.zip` as `KVRET/kvret_conv.zip`. The Git blob is `4e039f83b0a16462a8083cad9256e8a388234f0f`. | 473 |
| [CrossWOZ](https://github.com/thu-coai/CrossWOZ/tree/df82c9fdff91b9b130f2d6b89110d3870ba6260e) | Under `CrossWOZ`, retain the repository paths for the train, validation and test archives and three entity tables. | 1,239 |
| [BiToD](https://github.com/HLTCHKUST/BiToD/tree/a9bd74de9eecdc3d875cb4ebf6a6beaf9c30c2ff) | Under `BiToD`, retain the repository paths for the three English splits, three BSON tables, three API declarations and the English alias map. | 466 |
| [RiSAWOZ](https://github.com/terryqj0107/RiSAWOZ/tree/1e2d3be2b25a0540519db1664a172d85ddd62b29/RiSAWOZ-data) | Place `source-data.zip` and `RiSAWOZ-Database-and-Ontology.zip` directly under `RiSAWOZ`. | 333 |
| [JMultiWOZ 1.0](https://github.com/nu-dialogue/jmultiwoz/tree/master/dataset) | Save `JMultiWOZ/JMultiWOZ_1.0.zip` from Git blob `d5652056febc647bd5907aadd39ce39fe2ea2702`. | 132 |
| [DSTC2](https://github.com/matthen/dstc/releases/tag/v1) | Save `DSTC2/dstc2_test.tar.gz` and the [CamRestaurants SQLite table](https://github.com/RunzheYang/MORL/blob/68602002057762f0c5f318ecb9dddf36d0cc91ab/pydial/ontology/ontologies/CamRestaurants-dbase.db) as `DSTC2/cam.db`. | 150 |

## Build and check

Use an empty output folder for each run. The first example only requires the
CamRest676 archive. The complete build restores all 7,075 windows.

```sh
python tools/prepare_data.py --raw ../inputs --out ../smoke --dataset CamRest676 --limit 2
python tools/prepare_data.py --raw ../inputs --out ../dialogue-build
```

`--dataset` is repeatable. Quote `"MultiWOZ 2.2"` when selecting that source.
`--limit` takes the first positions per selected dataset. Partial builds
contain a smaller service catalog and are intended for interface tests only.

If you hold the separately exported private replay archive, verify the finished
build with the next command. It compares all visible inputs, model assignments
and projected catalogs, and re-executes both saved initial calls. It never
requests model generation.

```sh
python tools/prepare_data.py --out ../dialogue-build --compare ../dialogue
```

The reference build matched 7,075 windows, 14,150 initial service reads and
433 snapshots, counting the identical shared catalog separately for two
cohorts. The complete reference arguments were also checked locally against
the original scoring archives. This additional check needs the historical
annotations and is separate from `--compare`.

## What is reconstructed

- `tasks/<cohort>.jsonl.gz` contains the operation, prior visible history,
  intervening assistant message, follow-up and model assignments. A local key
  is derived from the original record to preserve model seeds.
- `services/<cohort>.json.gz` contains the public fields, labels, alias maps,
  version identifiers and projected read-only tables. Of the KVRET windows,
  430 use a dialogue-local catalog and 43 use the shared navigation database.
- `reference.jsonl` contains one scoring record per key with the expected
  arguments, executed service receipts and available source observations. Each
  query must match the complete result set. Empty results require exact
  arguments as well. This file belongs only to the scorer.
- `manifest.json` records source checksums and cohort counts. Initial model
  answers, recovery proposals and role judgments must be produced in a
  separate inference stage.

With `src` on the Python path, the following example opens a task without
reading the scoring file.

```python
from mscr.experiments.datasets import build, read_tasks

row = next(read_tasks("../dialogue-build"))
catalog, world, aliases = build(row)
operation = row["public"]["operation"]
fields = catalog.metadata(operation)
```

## Split and provenance

`data_splits/dialogue.csv` contains integer positions into the pinned public
inputs. The columns, in order, are dataset, shard, dialogue offset, first turn,
second turn, operation index, cohort, key recipe, initial model, recovery model
and a flag for whether an earlier adapter captured both result sets. That
flag describes evidence availability and never enters the task or model
prompt. The row positions can locate licensed data in the original source.
There are no stored utterances, answers or original dialogue identifiers.

All indices start at zero. The mapping tables are in
`src/mscr/experiments/datasets/sources.py`. Shards follow sorted file names
for MultiWOZ and test, validation, train order for CrossWOZ and BiToD. The
reader preserves array order and sorts map keys. DSTC2 pairs the log and
label files by a digest of their parent directory. The version namespace for
CrossWOZ and BiToD is preserved from the original joint service snapshot.

The fixed split recovers the actual historical assignments. It contains
300 project-held-out windows, 2,020 development windows, 4,325 reconstructed
windows and 430 windows with local catalogs. These cohorts include material
from different official partitions. Do not interpret the entire set as a
previously unseen test split. The separate 2,992 argument-only cases have a
different evaluation contract and are excluded here.
