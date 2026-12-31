# Scope selection and the two-query Harness

The scope solver takes a checkpoint and a **fixed candidate**. Its job is to
materialize the candidate with authorized edits. Reaching the candidate says
nothing about whether that candidate answers the user. The Harness checks the
actual transaction and service handoff. An independent task grader is still
needed to measure recovery.

## Try it offline

With the package on the Python path, run these commands from the repository
root. Use the normal Python interpreter with assertions enabled.

```sh
python -m mscr.host
python -m mscr.scope
python -m unittest discover -s tests -p test_scope.py -v
```

The example uses two queries, A then B, against a synthetic ribbon catalog.
Both start with narrow red ribbons. The candidate asks for wide blue ribbons in
A and wide red ribbons in B. B inherits values from A at the checkpoint.

| Cell | Before | Candidate | Physical edit |
| --- | --- | --- | --- |
| A.color | red | blue | Set blue |
| A.width | narrow | wide | Set wide |
| B.color | red | red | Override the new inherited blue with red |
| B.width | narrow | wide | Inherit A's new width without writing B |

The first command runs six transactions. The clean execution and a permutation
of independent writes pass. Four executions match the proposed values but
roll back. They write and restore a protected field, consume an obsolete parent
version, repeat a write, or read a cached response.

The second command enumerates 162 single-field scenarios, including absent
keys. The unit tests also cover matching result IDs with a stale version,
declared ordering constraints, checkpoint mismatches and incomplete evidence.

## Use the host

```python
from mscr import host

j, base, packet, spec, pin, world, registry = host.demo_inputs()
r = host.apply(j, base, packet, spec, pin, world, registry, host=host.READ_ONLY)
assert r["published"]
assert r["choice"]["ops"] == [("a", "color"), ("a", "width"), ("b", "color")]

bad = host.apply(
    j, base, packet, spec, pin, world, registry,
    host=host.READ_ONLY, transport=host.Transient(),
)
assert bad["tx"]["final"] == packet["pair"]
assert not bad["published"]
assert bad["after"] == bad["tx"]["start"]
```

For another local service, build the checkpoint pin with
`host.revision(spec, base["pair"])` **before** generating the candidate. Keep
the schema, checkpoint, directory and service under host control. Both calls
must use the same declared operation. The service implements
`query(operation, arguments)` with stable `ok`, `ids`, `version` and `view`
fields. The directory binds references to a user-visible transcript and the
current response. Arguments are strings and missing keys represent absence.
The host accepts only isolated, reversible, read-only queries without external
effects. Use the transport hooks solely to test this disposable SQLite adapter.

`choice` describes the planned scope and isolated probes. `tx` records the
attempt inside the savepoint, including the trigger log and materialized pair.
The historical field `tx["committed"]` denotes a completed **attempt**.
Use `published` for the final decision and `after` for the post-decision snapshot
digest. The database lives in memory for one call. No external mutation is
performed. `unresolved` records uncertain actions. On this read-only adapter,
uncertainty about the follow-up action alone does not veto publication.

## Interpret the ablations

| `arm` | Behavior on this host |
| --- | --- |
| `full` | Qualify the domain from verified dependencies and solve directly. |
| `no_cdq` | Hide the declarations. Read back an isolated trial when A changes. |
| `no_search` | Require the verified direct path. This is the search-only ablation. |
| `no_etac` | Disable the whole scope solver and apply the qualified upper bound. |
| `no_harness` | Retain baseline schema, service and packet checks but skip the additional process checks. |

The two-level model allows at most one implicit source for each B field. If
the host provides verified source declarations, the direct route needs no
trial. Under this assumption, removing search can leave the outcome unchanged.
The separate retrieval experiment exercises execution-based contraction.

## Provenance and validation

The release consolidates the study's SQLite store, dependency qualification,
receipt contracts, query publication path and controlled transports in
`scope.py`, `contracts.py` and `host.py`. It draws on the frozen phase 78 host,
its dependencies from phases 32–75 and the additional repeat and cache
interventions from phase 82. File lookups and historical experiment drivers
were removed. The synthetic catalog and examples are specific to this release.

Before packaging, the extracted adapter was run locally on 7,075 archived
checkpoints under all five arms. The serialized execution records matched the
stored digests. The same check covered 1,557 original and 13,682 additional
pairs of process interventions and controls, including unchanged cache
handoffs. These are paired executions on the same windows. The archive
contains private or separately distributed inputs and is omitted. The public
tests above use only generated examples.
