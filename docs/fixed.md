# Table 28 · Fixed evidence

This experiment holds the material available to every method constant.
The 22 GAIA and 33 AssistantBench questions overlap the later
[open-question study](retrieval.md). The fixed experiment also includes
64 GSM-Plus tasks. Keep the two studies separate.

Use Python 3.12 with assertions enabled and the package importable. The
first command uses a constructed example. The second requires the original
private inputs and does no network access or fresh inference.

```sh
python -m unittest discover -s tests -p test_fixed.py -v
python -m mscr.experiments.retrieval_fixed /path/to/private/fixed --output output/replayed
```

The script reconstructs all 119 initial states from the exact material
visible in each original solver prompt, then runs the original nine
comparison policies. It rebuilds the requests and their seeds, retrieves
only exact archived responses, executes the arithmetic tool and SQLite
branches, and checks the commit receipts. It compares the 1,071 resulting
branches with the frozen decision digests. A digest mismatch stops the run.

The output `fixed_summary.csv` gives one initial row and nine method rows
per dataset. `repaired` counts initially incomplete tasks that reach full
credit. `harmed` counts initially full-credit tasks that lose it. The
AssistantBench mean uses all 33 continuous scores. The two supervisor
variants are SupervisorAgent (on demand) and SupervisorAll (at each step).

After all decisions are frozen, default scoring verifies the answer digest
and uses the archived official score. To regrade with the installed
GAIA and AssistantBench evaluators described in [retrieval.md](retrieval.md),
add `--official`. This mode also recomputes GSM-Plus numeric equivalence
using the study's exact rational-number and explicit None rules.
At packaging time all 30 summary rows matched the archived comparison
after independent regrading.

Maintainers with the original archive and PyArrow can rebuild the private
folder with `python tools/export_fixed.py WORKSPACE PRIVATE_FOLDER`.
The export checks the input manifests, request signatures and task scores.
It uses the stored truncated text for attachment tasks. It stores references
apart from the model-visible inputs and response records. Keep the entire
private folder outside source control.
