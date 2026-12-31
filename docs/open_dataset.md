# Fresh GAIA and AssistantBench batches

Use independently authorized data, a local evidence collection and a loopback llama.cpp server. This command makes no web searches and never follows document URLs. A new local corpus changes the experiment. For the original 64-question panel and its saved search observations, follow [the replay instructions](retrieval.md).

## Inputs

Supply one or both dataset arguments. Each input accepts a JSON array, JSONL, or Parquet with optional PyArrow installed. The adapter reads these original fields.

| Input | ID | Task | Reference for scoring |
|---|---|---|---|
| GAIA validation | `task_id` | `Question` | `Final answer` |
| AssistantBench dev | `id` | `task` | `answer` |

For GAIA file questions, provide `--attachments extracts.json` mapping each exact `file_name` to its locally extracted text, or include `attachment_text` in the question record. The model receives up to 3,350 characters. No files named by benchmark records are opened. Missing extracts stop the run. To explicitly exclude file questions, pass `--text-only`. The command reports the number excluded and the number selected. `--limit N` selects the first N eligible questions per dataset in file order.

For `--evidence`, provide a directory containing only approved UTF-8 `.txt` or `.md` documents, or an array, JSONL or Parquet file with `title`, unique `url`, and `excerpt` or `text`. Use short, relevant passages. Keep labels, solutions and previously generated answers out of evidence. For example, a synthetic JSON array is

```json
[{"title":"Depot","url":"local:1","excerpt":"The depot inventory contains seven crates."}]
```

## Commands

Run with Python 3.12 and SQLite FTS5 after installing the project or adding `src` to `PYTHONPATH`. First check eligibility and build the in-memory index without contacting a model.

```sh
python -m mscr.experiments.open_dataset --gaia metadata.parquet --assistantbench dev.jsonl --text-only --evidence passages.jsonl --validate-only
```

Run a small batch with all nine policy adaptations sharing each initial checkpoint and local BM25 search results. Omit `--all-methods` to run only MSCR and its initial answer. Use an empty private output directory.

```sh
python -m mscr.experiments.open_dataset --gaia metadata.parquet --assistantbench dev.jsonl --text-only --limit 2 --evidence passages.jsonl --model qwen --url http://127.0.0.1:8080/v1 --all-methods --output private/run
```

Grade the saved answers using the same records, attachments and selection. This stage needs the upstream GAIA `scorer.question_scorer` and/or AssistantBench `evaluation.evaluator.question_scorer` on the Python path for the chosen datasets. It does not invoke a model. Alternatively, add `--official` to the inference command to grade after saving every prediction. Use only splits with released labels for scoring.

```sh
python -m mscr.experiments.open_dataset --gaia metadata.parquet --assistantbench dev.jsonl --text-only --limit 2 --score-only private/run/predictions.jsonl --output private/graded
```

Keep `predictions.jsonl` private. It contains model answers, hashed keys and usage. Scoring rejects missing, repeated or mismatched questions. The `scores.csv` file reports each dataset separately. Full credit defines correctness. Recovery is `fixed / failed` and harm is `harm / initial`, where `initial` counts initially correct tasks. A zero denominator gives an undefined rate. Partial credit contributes to `mean_score`. Initial usage covers the solver and verifier. Recovery usage includes the follow-up scout and each policy's logical calls, even when shared. These averages measure per-policy cost and should not be added to infer physical server traffic.

Run the offline synthetic tests with `python -m unittest discover -s tests -p test_open_dataset.py -v`.
