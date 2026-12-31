# TeamBench v1 with fresh local inference

This optional experiment uses the same IR1 and IR2 source documents, protected annotations, stale-file injections and role prompts as the [historical replay](teambench.md). It regenerates the clean and faulty provisional memos and all downstream model responses. The restore search calls the historical v1 broad-anchor procedure and its five-test deletion budget. The newer dialogue policy is separate.

## Prepare clean inputs once

Start from an authorized private TeamBench archive prepared with [the maintainer exporter](teambench.md#maintainer-export). The release contains no copies of TeamBench documents, answer keys, historical responses or model weights. From the repository root with the project installed, run

```sh
python -m mscr.experiments.files_live prepare ../teambench ../files-inputs
```

This writes `cases.json` with the original clean document corpus, question, fault location, protected annotations, template and model slot. It writes `goals.json` separately, with a digest linking each goal to the correct case. The resulting directory is sufficient for fresh runs. The original archive can be disconnected. Neither file includes historical role replies, selected scopes or grades for executed trials.

## Generate fresh continuations

Use a local llama.cpp-compatible server that supports the supplied JSON grammar, seeds and generation settings. The endpoint must be a literal loopback address. The command below selects one of the 36 historical repeat inputs.

```sh
python -m mscr.experiments.files_live run ../files-inputs --cohort repeat --slot qwen-local --url http://127.0.0.1:8080/v1 --model qwen-local --limit 1 --output ../files-test
```

Remove `--limit 1` to process the entire chosen slot. Choose a new empty output directory for every run. In the original 100-task batch, run the two slots separately with `--cohort batch --slot qwen` and `--cohort batch --slot phi`. The slot selects the input panel. Set `--model` to the name actually exposed by the server and record its weights, runtime and quantization. Model names alone cannot guarantee reproduction.

Every search probe and application uses a new temporary branch copied from the same initial checkpoint. Each executor, verifier and report writer consumes files produced on that branch. Physical writes, unchanged files, input versions, attestations and citation checks are evaluated on the filesystem. The private task grader is invoked only after all selected cases finish. It uses the Python scoring adapter from the historical replay. The upstream TeamBench grader does not run during fresh inference.

## Read the outputs

* `cases.csv` includes every attempted case. A clean joint pass followed by an injected joint failure determines eligibility for that run. The original 36 eligible checkpoints can produce fewer eligible cases with a different model or sampling runtime.
* `teambench_live.csv` reports each method's attempted, clean, injected and eligible counts. Clean and injected denote joint passes across all attempts. Recovery outcomes use eligible cases only. An eligible case with no passing anchor counts as unapplied and contributes no MSCR recovery.
* Each numbered JSON file contains parsed branch outputs, audit digests, search records and model request metadata. It may contain private task information. Keep the entire directory outside version control.

For the repeat cohort, MSCR, Full and NoRepair receive five matched draws. RestoreA receives one. Identical scope and draw pairs share a physical branch. In the batch, Direct, Full and MSCR each receive a first application when available. The token column covers search and the first application. Additional draws and initial setup are excluded from that column. The per-case request log covers all physical invocations.

## Validation

Run `python -m unittest discover -s tests -p test_files_live.py -v` without a server. These tests exercise fresh file generation, malformed verifier output, search and scoring with invented responses. A separate release check fed archived model responses into this new execution path for three repeat inputs and three inputs from each batch slot. Selected scopes and all branch digests matched the original archive in those nine cases. This checks protocol compatibility. No new model performance is claimed.
