# Open questions and adaptive retrieval

There are two experiments with overlapping questions. The open-question study
compares nine recovery policies at the solver and verifier checkpoint. The
retrieval study isolates the effect of deleting document updates while holding
the declared readers fixed. Its outcome is agreement of document identities
and versions. A match does not establish answer correctness.

## Offline protocol

Use CPython 3.12 with SQLite FTS5 and JSON functions. Keep assertions enabled.
Make `src` importable or install the package. The public tests use synthetic
evidence and a deterministic model callback.

```sh
python -m unittest discover -s tests -p test_retrieval.py -v
```

For the archived runs, the folder argument points to a **private local input
bundle** with a manifest and eight compressed JSON files. The repository does
not distribute benchmark questions, reference answers, page extracts, model
responses, or the third-party scorers.

```sh
python -m mscr.experiments.retrieval replay /path/to/private/retrieval --output output/replayed
python -m mscr.experiments.retrieval open /path/to/private/retrieval --output output/replayed
```

Both commands check file digests, reconstruct the original model requests and
use responses keyed by the complete request, including seed. A missing response
stops the run. Neither command contacts a server. The adapter reconstructs the
logical databases from the original inputs in memory. It checks the resulting
records against the original sealed execution digests. It does not execute SQL
loaded from the bundle.

### Scope selection and held-out queries

`replay` covers 53 updated checkpoints, 22 from GAIA and 31 from AssistantBench.
Each checkpoint supplies two directions of calibration. Both policies share
the primary reader and one calibration reader. The on arm runs MSCR, and the
off arm uses TraceGuard, the paper's W/o ETAC ablation. The second arm returns
to the broad update when the pinned updates alone fail.

1. The full-update first read drives the scout prompt. Each follow-up is
   limited to the first twelve words of its response. A different first read
   invalidates reuse of the scout's response.
2. Each arm independently reconstructs the index and applies its final scope.
   The two arms must agree on their visible reads, role requests and final
   answer. The implementation checks the shared search prefix too.
3. After freezing both directions, the evaluator builds another SQLite FTS5
   index for every subset. It checks the chosen scope and all tested neighbors,
   measures the minimum feasible writes, and runs the unseen query against
   both the chosen scope and the complete update. Only the evaluator can do
   this enumeration.

`retrieval_summary.csv` reproduces the paired comparison in Tables 8 and 32
(`tab:dyn`, `tab:cases`). `retrieval_deployments.csv` contains numeric
per-arm counts, calibration direction, dataset and route, without task IDs
or response content. Group rows overlap. Count the `all` rows once per arm.
In the frozen run, 3,156 subset-direction combinations were checked. The 106
pairs shared 53 underlying tasks. Committed writes fell from 358 to 314,
temporary writes rose from 748 to 946, and held-out mismatches rose from
6 to 7. The certificate covers only the frozen neighborhood and readers.

### End-to-end open-question recovery

`open` reuses 55 original first-answer checkpoints and reconstructs nine more
from frozen initial evidence and exact response records. The scout, optional
advice, solver, calculator, consumer, policy decisions, writes and Harness
checks run again. All nine methods use the same additional evidence for a
given question. The method names identify adaptations to this workflow.
The 64 tasks include all 11 cases without a new document update.

- `open_summary.csv` contains the initial results and the nine comparisons by
  dataset (`tab:open`). The score scales differ across benchmarks.
- `open_coverage.csv` reports the scout and page coverage (`tab:retrieval`).
- `open_controls.csv` reports receipt interventions and the stale-reader
  replay (`tab:opencontrols`). Each row has its own eligibility count.
- `open_repeat.csv` covers two additional verifier draws for applicable
  MSCR, Direct and Full branches.
- `open_failures.csv` counts initially incomplete tasks that no method fixed.

Default scoring uses the saved official score for each newly produced answer,
keyed by task and the exact answer digest, after all methods finish. To
regrade the predictions from reference answers, make the archived GAIA
`scorer.question_scorer` and AssistantBench
`evaluation.evaluator.question_scorer` modules importable and run

```sh
python -m mscr.experiments.retrieval open /path/to/private/retrieval --official
```

The optional mode uses the upstream evaluators and checks every returned
score against the saved score. The reference environment used NumPy 2.2.6
and SciPy 1.15.3. During packaging, all 576 method executions and the 212
index deployments matched their original decision digests. Independent
official scoring also matched, including the intervention and repeat runs.

## Fresh local inference

A fresh experiment can start from one JSON record with a GAIA `Question`,
an AssistantBench `task`, or a generic `question`. For a file-based question
provide authorized extracted text as `attachment_text`. The loader ignores
reference answers. A separate local JSON array supplies documents. Each
document must have string fields `url`, `title` and `excerpt`, with unique
URLs. For example the following two files are sufficient for an interface test.

**question.json**

```json
{"question":"How many seats are in the Cedar room after the renovation?"}
```

**corpus.json**

```json
[
  {"url":"doc:1","title":"Cedar room","excerpt":"There were eight seats before renovation."},
  {"url":"doc:2","title":"Renovation handover","excerpt":"The Cedar room now has twelve seats."}
]
```

With an explicitly configured loopback llama.cpp service, run

```sh
python -m mscr.experiments.retrieval_fresh question.json corpus.json --url http://127.0.0.1:8080/v1 --model qwen --all-methods --dynamic --controls
```

The command reads the local corpus using BM25 and never follows URLs.
The dynamic comparison requires updated evidence and can therefore return
an empty list. The fresh loader uses a GBNF grammar for JSON fields. Archive
replay instead reconstructs the original JSON schema request exactly.
The live command prints answers and counts to the local terminal. It does
not grade those answers. A local corpus, different seeds or another model
can change the results, so these runs are separate from the frozen tables.

For a custom approved evidence provider or a different local model, use
`mscr.experiments.retrieval_open.run_question(question, text=..., lookup=...)`.
The text callback accepts system and user messages plus keyword arguments
`seed`, `max_tokens`, `temperature` and `grammar`. Return a string.
The lookup callback receives the generated query and returns either
`None` for a withheld request or an object with `query`, up to five
`sources`, and a `page` object. For an unread page set `opened` to false
and `lines` to an empty array. Otherwise provide the first source's URL,
an `opened` flag and extracted text lines. The caller is responsible for
the callback's access controls. No search credentials are required.

## Maintainer export

With the original research workspace and PyArrow 26.0.0 available, run
`python tools/export_retrieval.py WORKSPACE PRIVATE_FOLDER`. The destination
must be outside the repository. The exporter verifies source manifests,
the original SQLite files, the bindings reconstructed from the recorded
retrieval outputs and the role request signatures. It retains only the
required responses, usage, evidence, references and verification records.
Keep this folder private.
