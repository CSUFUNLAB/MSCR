# Adaptive ETAC for document retrieval

The retrieval adapter chooses which document versions to publish. A sufficient
scope reproduces the identifiers and versions read under the complete update
for all declared queries. This check says nothing about the correctness of a
generated answer or about a future query.

Use Python 3.12 with SQLite FTS5 and JSON functions. The adapter creates an
in-memory index, runs isolated probes, applies the selected scope once, checks
the receipt and protected state, and closes the database. It makes no network
calls. Place `src` on the Python import path or install the package.

## An update that matters even though nobody reads it

```python
from mscr.search import recover

def doc(text):
    return {"title": "", "text": text}

old = {"a": doc("other"), "b": doc("target target"), "c": doc("red")}
patch = {"a": doc("target"), "b": doc("changed"), "c": doc("blue")}

result = recover(old, patch, "target", ["unmatched"], protected={"note": "keep"})
print(result["mandatory"])           # ['a']
print(result["plan"]["scope"])       # ['a', 'b']
print(result["plan"]["route"])       # contract
print(result["plan"]["cert"]["issued"])  # True

baseline = recover(old, patch, "target", ["unmatched"], method="TraceGuard")
assert result["reads"] == baseline["reads"]
assert len(result["receipt"]) == 2
assert len(baseline["receipt"]) == 3
```

Only `a` is read after applying the complete update. If we publish only `a`,
the old version of `b` ranks higher for the first query. Replacing `b` restores
the intended read. The update to `c` can be removed for these consumers. A
later reader searching for “blue” would miss `c`. The tests demonstrate this
failure and the effect of declaring that extra query before selection.

## Inputs and outputs

- `old` and `patch` map string identifiers to JSON documents with string
  `title` and `text` fields. Extra fields participate in version hashes.
  Each update replaces one document or adds a new one. Each key has one writer.
- `first` is the initial query. The adapter retrieves one document by BM25.
  `continuations` supplies a nonempty sequence of follow-up strings or a
  callback that receives the first full-update retrieval once and returns
  such a sequence. Each row has `key`, `v` and `doc`. Each follow-up retrieves
  up to two documents, excluding the first result. If a probe changes the
  first read, the adapter rejects that probe without using its follow-ups.
  The original tokenizer keeps up to 20 distinct English alphanumeric terms
  after filtering. Empty retrieval is allowed.
- `method="MSCR"` enables adaptive contraction. `"TraceGuard"` is the
  no-search ablation. `"Full"` applies every supplied update without probes.
  `protected` optionally maps string keys to string values. The first query
  is always protected.
- `plan.tests` lists the logical probes and their outcomes. The default
  `limit=6` allows six checks after the broad anchor, including the required
  set probe and repeated scopes. `trace` records physical costs. Compute
  temporary writes with `sum(len(t["log"]) for t in result["trace"])`.
  A cache hit charges no queries or writes. The final application is separate.
- `receipt` lists the final writes as key, previous version and new version.
  `reads` contains identifiers and versions. `documents` includes the retrieved
  contents. Avoid logging those contents if using private documents.
  `checkpoint` and `application_hash` are logical state digests. The caller's
  dictionaries remain unchanged.

## When search runs

The complete set of changed bindings supplies an execution-tested anchor.
Updated versions present in its reads are pinned. If these updates reproduce
all declared reads on their own, the adapter stops. Otherwise `TraceGuard`
falls back to all changes. MSCR starts from the broad anchor and tries to
delete one unpinned update at a time in sorted order. It restarts the scan
after each accepted deletion. A savepoint protects the common pinned prefix.
The final application starts from the original checkpoint.

Only a completed search issues a deletion-1 certificate in `plan.cert`.
It covers legal single deletions in the frozen neighborhood for the declared
consumers. Global optimality and robustness to changed queries remain open.
Budget exhaustion returns the latest sufficient scope with `issued=False`.
Direct routes do not create a search certificate.

## Implementation and validation

`search_core/` retains the original v1 envelope, anchor, contraction and
certificate modules. `search_store.py` adapts the phase 68 SQLite store.
`search.py` combines the phase 68 policy, phase 72 prefix reuse and phase 73
multi-reader checks used in the phase 81 search comparison. Here callers
supply documents and follow-ups, replacing the archived SQLite loader and
model response cache. This package omits model calls, dataset acquisition,
answer grading and the private experiment logs.

Before packaging, both arms were checked locally on 53 archived checkpoints
in two calibration directions each. All 212 runs matched the archived plans,
traces, reads, mandatory sets, receipts and state digests. The public tests
use only constructed examples. With the package importable, run

```sh
python -m unittest discover -s tests -p test_search.py -v
```
