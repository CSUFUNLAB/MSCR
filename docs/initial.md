# Generating the shared checkpoint

Prepare source windows as described in [datasets.md](datasets.md). Each row carries separate assignments for the initial model (`start`) and the recovery model (`model`). The initial generator uses only the public window, its seed key, the starting model assignment and a read-only service. It never opens `reference.jsonl`.

## Fresh inference

Run a local llama.cpp-compatible endpoint for the model assigned to the row. With the project installed, a single window can be initialized as follows.

```python
from mscr.experiments import datasets, initial
from mscr.experiments.backend import LocalModel

row = next(datasets.read_tasks("../prepared", "held"))
model = LocalModel("http://127.0.0.1:8080/v1", row["start"])
checkpoint = initial.create(row, datasets.build(row), backend=model)
```

The example assumes the server exposes the correct model under the assigned alias. When running the full panel, route each row to its assigned model and share the resulting checkpoint across policies. A fresh model run can differ with weights, quantization and runtime.

The first prompt includes the operation schema and initial request. Its cleaned arguments are executed on the prepared service. The second prompt includes the follow-up, the first arguments and up to 640 characters of the first receipt. Both calls use a JSON grammar, a 256-token cap, temperature 0.8, top-p 0.95 and top-k 20. The seed is `seed("common35", row["start"], row["key"], "start", stage)` for stage `a` or `b`. An invalid argument object is recorded and replaced with an empty argument dictionary for execution. The generator makes no automatic retries. The output contains arguments, versioned receipts, visible bindings, invalid stages and token bills. These two calls are common setup costs.

## Replaying archived first replies

Only custodians of the original local inference records need this step. The dialogue archive must already exist. Keep all inputs and generated replies outside the repository.

```sh
python tools/export_initial.py --source ../original-research-tree --output ../dialogue
```

The exporter reads the calls for `held`, `hist`, `rebuild` and `extra` from `phase54`, `phase54_history`, `phase54_transfer` and `phase55/extend/run`, respectively. It verifies the SHA-256 digest of each request, billing totals, regenerated prompts and complete checkpoint against the archive. The additional files under `initial/` contain raw model replies and request metadata. No HTTP headers are exported. They may contain licensed content and must stay private.

```python
from pathlib import Path
import gzip
import json
from mscr.experiments import datasets, initial

root = Path("../dialogue")
with gzip.open(root / "initial/held.json.gz", "rb") as stream:
    replies = json.load(stream)
for row in datasets.read_tasks("../prepared", "held"):
    checkpoint = initial.create(row, datasets.build(row), replay=replies[row["key"]])
```

The replay consumes no network service. It reproduces the original requests, validates their identities and reexecutes both reads. It requires trusted response archives. Request digests alone cannot attest to response contents. During release preparation, all 7,075 checkpoints reconstructed from raw source windows and 14,150 archived replies matched the historical packets, including receipts, bindings and bills.

Run `python -m unittest discover -s tests -p test_initial.py` for an offline synthetic check covering fresh generation, replay and drift rejection.
