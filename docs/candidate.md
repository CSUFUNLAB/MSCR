# Candidate generation for two dependent reads

Run `python examples/candidate_demo.py` with the package installed or `src` on
`PYTHONPATH`. The synthetic catalog initially searches for blue items even
though the user requested red. The follow-up should keep the chosen color and
add a size constraint. The example supplies deterministic responses to the
two model requests. It executes the service, generates the candidate, then
passes it to the SQLite host. One write changes both reads through inheritance.

## Integration

```python
from mscr import candidate, host

catalog = candidate.Catalog({op: fields}, registry)
base = candidate.checkpoint(j, original_pair, registry, service.query)
spec = dict.fromkeys("ab", host.declaration(op, fields))
pin = host.revision(spec, base["pair"])
packet = candidate.generate(j, base, catalog, ask, service.query)
result = host.apply(j, base, packet, spec, pin, service, registry, host=host.READ_ONLY)
```

- `j` contains exactly `operation`, `question`, `announcement` and `follow`.
  Use `User: ` and `Assistant: ` prefixes for dialogue turns. The announcement
  contains just the visible assistant message. Keep any private grading
  information outside the adapter.
- `original_pair` maps `a` and `b` to stored filter dictionaries. The
  checkpoint helper reads them from the same service snapshot. When replaying
  existing traces, supply the original checkpoint and its pin instead of
  rebuilding either from changed data.
- `service.query(operation, args)` performs a read without side effects. Its
  receipt supplies `ok`, an ordered list of `ids`, a stable `version` and a
  public `view` with `tool`, `ok`, `count` and `shown`. The directory maps
  persistent IDs to visible labels. See [the example](../examples/candidate_demo.py)
  for the field definitions and directory shape.
- `ask(stage, frame, request)` receives the stage (`a` or `b`), the public
  operation frame and `(system, user, grammar, max_tokens)`. Return a parsed
  JSON object, or `None` for an invalid reply. Stage A proposes filters.
  Stage B sees the selected parent's actual result and proposes an action
  such as `ADD`, `REPLACE`, `REMOVE` or `KEEP`. Follow the supplied grammar.
  Only use isolated services, since the generator can issue several probes.
- Optional `rolespec=candidate.classify_roles(fields, call)` binds overlapping
  fields to directed roles when two schema-only prompts in opposite orders
  agree. Cache the result per schema and backend. The callable signature
  and output format are documented in `classify_roles`. Omitting the map
  leaves the text and evidence checks active. `aliases` accepts a public
  mapping of alternative spellings to canonical values.
- For exact replay, `bills` can be a list populated by `ask` in call order.
  Each entry has `role`, `seed`, `id`, `tokens` and `finish`. Without bills
  the example records only the two stage names. It makes no token estimate.

## Experimental switches

Pass `arm=` to `candidate.generate`. All variants retain the same downstream
scope solver and host unless a caller explicitly changes those components.

| Value | Candidate policy |
| --- | --- |
| `MSCR` | Full two-stage policy |
| `no_AB_refine` | Skip alternative edits and the two semantic refinement passes |
| `no_role` | Skip field-role reconciliation |
| `no_refine_role` | Skip both refinement and field-role reconciliation |
| `no_AB_guard` | Relax both candidate replacement guards for eligible proposals |

The numerical suffixes in `candidate_impl` identify the original implementation
modules. The main generator is `mscr57.recover`. It uses `edits51` and
`semantics52` for execution-guided refinements and `roles57` for field checks.
`consumer58`, `resume60` and `intent63` handle expired bindings and unresolved
follow-ups. The preflight derives a new read only from evidence tied to the
checkpoint. The host still decides whether to publish. The candidate alone
does not establish task success.

## Release validation and limits

The portable entry point replaces the historical research runner's dynamic
source substitutions with explicit switches. The provider, operation metadata,
role maps, aliases and immutable data store are supplied by the caller. The
original English and multilingual patterns are retained. These rules cover the
two-query record-set protocol. They do not authorize external actions or
implement arbitrary business APIs.

During packaging, we replayed the five policies on the same 7,075 archived
windows with the original service adapters and saved model replies. The
system and user prompts, grammars and output limits matched both requests
in each run. All 35,375 canonical packet digests matched the recorded
experiment. This checks the port on the archived inputs. The raw dialogues,
model replies and service data remain outside this distribution. The
included offline tests exercise synthetic inputs.
