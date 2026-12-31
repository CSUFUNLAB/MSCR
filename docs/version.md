# Experiment and source map · 2.0.0

The active dialogue implementation uses the frozen phase 78 publication contract. Source files with smaller suffixes retain the research lineage of the candidate policy. The newer phase 80 comparison and phases 81–82 interventions exercise that contract. Do not assign their numbers to alternative MSCR methods.

## Paper evidence

| Tables | Stage in `run_suite.py` | Computation performed | Principal output |
|---|---|---|---|
| 1–4, 12–21, 23 | `dialogue` | Rebuild both initial calls and five candidate settings. Reissue all recovery prompts and compare nine methods with the same ledger and publication checks. The four host variants reuse MSCR proposals. | `dialogue/summary.csv` and four per-window CSVs |
| 5–7, 24–25 | `dialogue` | Measure state operations and tests, then enumerate authorized subsets on each single-error window. Check both query results against hidden targets. | `positions`, `probes`, `temp`, `writes`, `subsets`, `feasible`, `restricted`, `needs_other` and `helped_other` |
| 8, 32 | `retrieval` | Test document-update scopes under two reader assignments with replayed scout responses. | `retrieval/retrieval_summary.csv` |
| 9, 33–34 | `controls` | Reexecute paired handoffs, unauthorized writes and lawful reorderings on physical transactions. Table 34 is illustrative. | `controls/conditions.csv`, `controls/audit_levels.csv` |
| 10, 29–30 | `open` | Replay advice, solving, calculator calls, consumer checks, recovery and handoff controls on 64 questions. | `open/open_summary.csv`, `open/open_controls.csv`, `open/open_coverage.csv` |
| 11 | Source definitions | Read the [contract](../src/mscr/contracts.py) and [host](../src/mscr/host.py). | Interface definitions |
| 22 | `dialogue` and [optional intervals](paired.md) | Rejoin the trial CSVs on paired windows, including the sensitivity analysis that excludes development. | `paired/distribution.csv` and `paired/pairs.csv` |
| 26–27 | `parameters` | Recreate the historical phase 58 parameter policy under the phase 65 comparison. The host acknowledges argument submission. | `parameters/parameter.csv`, `parameters/parameter_sources.csv` |
| 28 | `fixed` | Rebuild 119 initial states, compare nine methods and rerun the calculator and transactions. | [Fixed evidence procedure](fixed.md) |
| 31 | `gpqa` | Regrade surviving answer choices, reconcile request failures and identify missing responses by endpoint and method. | `gpqa/report.txt` |
| 35–36 | `teambench` | Replay original v1 file recovery on 236 model/checkpoint pairs with physical writes, protected annotations and repeated continuations. | `teambench/teambench.csv` |

Each stage reconstructs its evidence at the granularity listed. The suite generates experiment outputs and separate results files. It does not typeset the paper or recreate every historical layout. The release includes the eight comparator configurations actually evaluated in the primary experiment. Dittany had no verified original implementation or row in this comparison.

## How the modules interact

1. [Dataset preprocessing](datasets.md) identifies the public dialogue context and builds both read services and separate references. [Initial generation](initial.md) creates the shared checkpoint. Neither role sees a reference label.
2. [Candidate generation](candidate.md) produces an edited pair from the visible context, past receipts and schema. The two main interventions are candidate refinement (`no_AB_refine`) and field reconciliation (`no_role`). `no_refine_role` removes both. `no_AB_guard` relaxes the candidate replacement guard. These interventions measure proposal quality.
3. [CDQ and scope execution](scope.md) operate on a fixed proposal. `no_cdq` suppresses the dependency declarations. The internal historical name `no_etac` corresponds to **no_solver** in the tables. It disables the direct solver as well as search. `no_search` disables deletion search alone. On deterministic field materialization, direct execution already suffices. The [retrieval experiment](retrieval.md) evaluates search where a smaller write set may preserve the observable consumer results.
4. The [Harness](../src/mscr/host.py) evaluates the execution before admitting it. `no_harness` keeps the basic service and schema checks and removes the additional process checks. The separate [audit](../src/mscr/audit.py) grades captured evidence. The [paired controls](dialogue.md) test both missed violations and false rejections. Reordering two independent writes alone does not violate the contract.

## Reproducibility boundaries

- **Dialogue.** The optional [controller worker](../src/mscr/experiments/upstream_worker.py) extracts pinned parts of DoVer, ReIn and SupervisorAgent. It supplies mock agent transports and the common tool interface. Live inference uses the new local reply for each call. Offline inference can use the same worker or replay the archived control decision. A method label denotes this adapted policy.
- **Open and fixed QA.** The default scorer verifies the regenerated output and uses its saved score for official external graders. `--official` calls the corresponding installed original scorers. GSM-Plus uses a numerical test. Frozen evidence preserves the original retrieval observations. [New questions](open_dataset.md) use the user's local corpus.
- **TeamBench.** The file experiment recomputes the Python predicate and compares it with archived official verdicts. The original shell grader is not executed by default.
- **GPQA.** Only the saved outcomes survive for two methods at two endpoints, totaling 556 records. These rows cannot provide independent evidence about parsing, prompts or inference. See [GPQA](gpqa.md).
- **Cost.** The dialogue comparison counts the two scheduled action calls plus method-specific guidance and verification. Its token metric excludes the initial attempt, offline schema work and evaluation. Retrieval writes, file writes and changes in query fields have different units. Do not pool them.

All export scripts under `tools/export_*.py` are for maintainers with a trusted historical research tree. No such tree is required by the ordinary replay or live entry points. The bundled code uses relative imports and Python interfaces to replace the original environment-specific loaders.
