# TeamBench file recovery

This historical experiment uses the budget (IR1) and code-name (IR2)
generators, explicit stale-value injections, and archived model continuations.
Its write unit is a file. The report in Appendix F separates these results
from the two-query and retrieval comparisons.

## Running the code

Use CPython 3.12 with assertions enabled. With the package importable, run
the synthetic checks without downloads or a model server.

```sh
python -m unittest discover -s tests -p test_teambench.py -v
```

The private replay requires `files.json.gz`, `grades.json.gz` and a manifest
from an authorized copy of the original experiment. These inputs stay
outside the repository.

```sh
python -m mscr.experiments.teambench /path/to/private/teambench --output output/replayed
```

The command writes `teambench.csv` with summary rows per template and the
corresponding totals. Do not add the totals to the individual template rows.
It does real local file I/O for each branch. Intermediate files reside in
temporary directories and are removed when each case finishes.

## What the replay does

1. Regenerate the clean and stale document views. Rebuild both provisional
   memos from recorded model responses and verify the two checkpoints.
2. For each trial, copy the starting files to a new directory, restore the
   selected files from the clean checkpoint and read back the resulting
   versions. The executor consumes A, the verifier checks B, and the writer
   reads both records. The original prompts, seeds and response constraints
   must match the request digests. A mismatch halts replay.
3. Reconstruct the saved records, their input versions and the citation
   attestation. Compare the protected annotation and unselected files.
   The adapter observes its own writes and file hashes. It is not a
   system-wide file monitor.
4. Run the v1 anchor and contraction code. The historical file experiment
   starts at all three files, tries removing the memo first, then A and B,
   restarts after an accepted deletion, and allows five deletion checks.
   Search sees the public execution checks. Only after selecting the scope
   and executing the continuations does the evaluator access reference data.
5. Check all 2,270 physical branches against the archived write and state
   digests. Recompute the task predicate using the project's Python grading
   adapter and compare it with the original TeamBench verdict for every
   branch. The archived stock grader is not executed by the public script.

## Reading the two cohorts

**`batch`** corresponds to `tab:files`. Qwen3-4B and Phi-3.5-mini each use
the same 100 tasks. Only a passing clean run and failing injected run admit
a checkpoint. Use `eligible`, `joint` and `writes` for the first application.
An eligible case with no passing anchor remains in the denominator and
increments `unapplied`. The historical ETAC label maps to MSCR. Direct
selects the first scope that passes the two templates' necessary evidence
check. Full restores A, B and the memo. These template-specific prompts
and citation checks are part of the file adapter.

**`repeat`** corresponds to `tab:resample`. Qwen3-4B-Instruct-2507 at
temperature 0.8 supplies the 36 checkpoints. MSCR and Full use five matched
draws per checkpoint. `answers` and `joint_draws` count successes across all
draws, including the first. `shared_failures` counts failures on the same
checkpoint and draw across both methods. `stable` counts identical parsed
records within the `repeated` checkpoints. The auxiliary NoRepair control
has five draws, while RestoreA has only one. Its name means restoring
file A regardless of which file was stale.

For both cohorts, `probes` counts scope tests. `tokens` covers search and
the first application. `writes` counts the first application's file writes,
including equal-content overwrites. `changed` counts only changed file
contents. Report these metrics separately.

## Maintainer export

```sh
python tools/export_teambench.py REPLICATION BATCH TEAM_BENCH PRIVATE_FOLDER
```

The positional arguments designate the 36-case replication folder, the
first batch's test folder, the trusted pinned TeamBench source checkout
and a private destination outside this tree. The exporter checks the
generated corpus and request signatures. It keeps raw responses and
evaluation references in separate compressed files. Do not publish the
private export. No third-party task generators or model weights are
bundled in the repository.
