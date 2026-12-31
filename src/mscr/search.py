"""Adaptive ETAC for versioned documents and downstream readers."""
import sqlite3
from collections.abc import Sequence
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import asdict
from . import search_store as store
from .search_core.anchor import acquire_sufficient_anchor
from .search_core.contracts import RecoveryEvaluation
from .search_core.contraction import contract_sufficient_anchor
from .search_core.envelope import RecoveryEnvelopeLadder

@contextmanager
def trial(db):
  db.execute("SAVEPOINT probe")
  try:
    yield
  finally:
    db.execute("ROLLBACK TO probe")
    db.execute("RELEASE probe")

class _Readers:
  def __init__(self, first, follow):
    self.first, self.follow, self.observed = first, follow, None

  def observe(self, db):
    first = store.find(db, self.first, 1)
    mark = store.fingerprint(first)
    if self.observed is None:
      self.observed = mark
      q = self.follow(deepcopy(first)) if callable(self.follow) else self.follow
      if (not isinstance(q, Sequence) or isinstance(q, (str,bytes)) or not q
          or not all(isinstance(s,str) for s in q)):
        raise ValueError("invalid follow-up queries")
      self.queries = tuple(q)
    if mark != self.observed:
      return [mark], [first]
    skip = [r["key"] for r in first]
    rows = [first] + [store.find(db,q,2,skip) for q in self.queries]
    return list(map(store.fingerprint, rows)), rows

def choose(db, task, readers, method, limit, start):
  tests, trace, cache = [], [], {}
  domain = tuple(store.delta(task))
  required = reference = prefix = None

  def plan(scope, route, **extra):
    if len(tests) != len(trace) or len(tests) > limit + 1:
      raise RuntimeError("invalid accounting")
    result = dict(method=method, scope=sorted(scope), route=route, tests=tests, **extra)
    return result, trace, required, reference

  def probe(keys):
    nonlocal required, reference, prefix
    scope = list(keys)
    if keys != tuple(sorted(set(keys))):
      raise ValueError("invalid scope")
    if keys in cache:
      trace.append(dict(scope=scope, log=[], kind="cache", queries=0))
      data = cache[keys]
    else:
      # Pin the mandatory prefix once, roll back only extensions.
      if required is None:
        if keys != domain:
          raise RuntimeError("expected full anchor")
        mode, base = "anchor", []
      elif prefix is None:
        if scope != required:
          raise RuntimeError("invalid prefix")
        store.materialize(db,task,scope)
        prefix = store.state(db)
        mode, base = "prefix", required
      else:
        mode, base = "extension", required
      expected = prefix or start
      if not set(base) <= set(scope) or store.state(db) != expected:
        raise RuntimeError("invalid trial start")
      extra = [k for k in keys if k not in base]
      with trial(db):
        store.materialize(db,task,extra)
        log = store.receipt(db,task,scope,base+extra)
        reads, _ = readers.observe(db)
        data = dict(scope=scope, reads=reads, log=log, signature=store.state(db))
      if store.state(db) != expected:
        raise RuntimeError("trial leaked")
      if required is None:
        reference = reads
        required = sorted(set(keys) & {k for row in reads for k,_ in row})
      cost = log[len(base):] if mode == "extension" else log
      trace.append(dict(scope=scope, log=cost, kind=mode, queries=len(reads)))
      cache[keys] = data
    ok = data["reads"] == reference
    row = dict(kind="trial" if tests else "anchor", ok=ok, **data)
    tests.append(row)
    if keys:
      evidence = dict(snapshot=data["signature"], receipt=store.sig(row))
      return RecoveryEvaluation(keys, ok, evidence=evidence)

  if method == "Full":
    return plan(task["patch"], "all")
  if not domain:
    return plan([], "identical")
  anchor = acquire_sufficient_anchor(RecoveryEnvelopeLadder.broad(domain, start), probe)
  if not anchor.anchor_scope:
    raise RuntimeError("no anchor")
  if required == list(domain):
    return plan(domain, "all_required")
  probe(tuple(required))
  if tests[-1]["ok"]:
    return plan(required, "lower_bound")
  if method == "TraceGuard":
    return plan(domain, "fallback_full")
  free = tuple(k for k in domain if k not in required)
  sol = contract_sufficient_anchor(anchor, probe, free, budget=limit+1-len(tests),
                                   non_removable_units=tuple(required))
  route = "contract" if sol.certificate.issued else "budget"
  return plan(sol.selected_scope, route, cert=asdict(sol.certificate),
              termination=sol.termination_reason.value, pinned=required)

def recover(old, patch, first, continuations, *, method="MSCR", limit=6, protected=None):
  if method not in ("MSCR","TraceGuard","Full") or type(limit) != int or limit < 1:
    raise ValueError("invalid search policy")
  fields = dict(protected or {})
  if fields.setdefault("first",first) != first or not isinstance(first,str):
    raise ValueError("invalid protected query")
  if not all(isinstance(x,str) for x in (*fields,*fields.values())):
    raise ValueError("invalid protected fields")
  task = dict(old=deepcopy(dict(old)), patch=deepcopy(dict(patch)), protected=fields)
  for items in (task["old"],task["patch"]):
    for k, doc in items.items():
      if (not isinstance(k,str) or not k or not isinstance(doc,dict)
          or not all(isinstance(doc.get(f),str) for f in ("title","text"))):
        raise ValueError("invalid document")
  with closing(sqlite3.connect(":memory:")) as db:
    store.initialize(db,task)
    start, readers = store.state(db), _Readers(first,continuations)
    with trial(db):
      plan, trace, required, reference = choose(db,task,readers,method,limit,start)
    if db.in_transaction or store.state(db) != start:
      raise RuntimeError("checkpoint changed")
    with db:
      db.execute("BEGIN")
      scope = plan["scope"]
      store.materialize(db,task,scope)
      receipt = store.receipt(db,task,scope,scope)
      reads, docs = readers.observe(db)
      if reference is not None and reads != reference:
        raise RuntimeError("reader mismatch")
      if dict(db.execute("SELECT k,v FROM protected")) != fields:
        raise RuntimeError("protected state changed")
    return dict(plan=plan, trace=trace, checkpoint=start, reads=reads, receipt=receipt,
                application_hash=store.state(db), mandatory=required, documents=docs)
