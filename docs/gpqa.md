# GPQA continuation replay

Table 31 compares four answer-continuation policies on the same 139 previously failed questions at each of four endpoints. The unit of observation is one question, endpoint and method. The 2,224 observations include failed requests and invalid responses. This is an offline audit of historical answers. It measures answer correctness only. It cannot establish successful state restoration or protection of intermediate work.

## What can be reproduced

Run the scorer tests with the module importable or run the full test suite with `python -B reproduce.py --verify`. To check a separately authorized archive, run

~~~sh
python -m mscr.experiments.gpqa --archive ../gpqa --check
~~~

The status fingerprint covers all five outcomes for each endpoint and method. Each cohort position must occur once per group. Some legacy answers survive only as status records. Those rows cannot be rescored independently. Keep the files `continuations.jsonl` and `labels.json` outside the checkout.
