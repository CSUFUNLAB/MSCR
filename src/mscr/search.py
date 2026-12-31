"""Adaptive ETAC for versioned retrieval. See docs/search.md for the protocol."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import asdict, replace
import sqlite3

from . import search_store as store
from .search_core.anchor import acquire_sufficient_anchor
from .search_core.contracts import passed, rejected
from .search_core.contraction import ContractionTermination, contract_sufficient_anchor
from .search_core.envelope import EnvelopeConstructionKind, RecoveryEnvelope, RecoveryEnvelopeLadder

__all__ = ["recover"]


@contextmanager
def _temporary(db, name):
    # Savepoint names are internal constants. Never commit a search branch.
    db.execute(f"SAVEPOINT {name}")
    try:
        yield
    finally:
        db.execute(f"ROLLBACK TO {name}")
        db.execute(f"RELEASE {name}")


def _check_queries(queries):
    if (not isinstance(queries, Sequence) or isinstance(queries, (str, bytes))
            or not queries or not all(isinstance(q, str) for q in queries)):
        raise ValueError("continuations must supply a nonempty sequence of query strings")
    return tuple(queries)


class _Readers:
    """Bind follow-ups once to the first read of the broad update."""

    def __init__(self, first, continuations):
        self.first = first
        self.continuations = continuations if callable(continuations) else _check_queries(continuations)
        self.observed = None

    def observe(self, db):
        first = store.find(db, self.first, 1)
        fingerprint = store.fingerprint(first)
        if self.observed is None:
            self.observed = fingerprint
            queries = self.continuations
            if callable(queries):
                # The callback receives its own copy, never the checkpoint connection.
                queries = _check_queries(queries(deepcopy(first)))
            self.queries = queries
        if fingerprint != self.observed:
            # These continuations have no evidence for a different first read.
            return [fingerprint], [first]
        skip = [r["key"] for r in first]
        rows = [first] + [store.find(db, q, 2, skip) for q in self.queries]
        return [store.fingerprint(x) for x in rows], rows


class _JointSearch:
    """Charge the broad anchor, reuse only the pinned prefix and exact trials."""

    def __init__(self, db, task, readers):
        self.db, self.task, self.readers = db, task, readers
        self.start = store.state(db)
        self.cache, self.trace, self.tests = {}, [], []
        self.required = self.prefix = self.reference = None

    def _execute(self, scope, order):
        events = store.receipt(self.db, self.task, scope, order)
        readings, _ = self.readers.observe(self.db)
        return dict(scope=scope, reads=readings, log=events, signature=store.state(self.db))

    def check(self, scope):
        key = tuple(scope)
        scope = list(key)
        if key != tuple(sorted(set(scope))):
            raise ValueError("scope must have distinct keys in sorted order")
        if key in self.cache:
            self.trace.append(dict(scope=scope, log=[], kind="cache", queries=0))
            return self.cache[key]

        if self.required is None:
            if scope != store.delta(self.task):
                raise RuntimeError("the first probe must be the broad anchor")
            with _temporary(self.db, "whole"):
                store.materialize(self.db, self.task, scope)
                result = self._execute(scope, scope)
            if store.state(self.db) != self.start:
                raise RuntimeError("anchor leaked into checkpoint")
            self.reference = result["reads"]
            seen = {k for reading in self.reference for k, _ in reading}
            self.required = sorted(seen.intersection(scope))
            kind, charged = "anchor", result["log"]
        else:
            if not set(self.required).issubset(scope):
                raise RuntimeError("mandatory document removed")
            initial = self.prefix is None
            if initial:
                if scope != self.required:
                    raise RuntimeError("the pinned prefix must be tested first")
                store.materialize(self.db, self.task, scope)
                self.prefix = store.state(self.db)
            if store.state(self.db) != self.prefix:
                raise RuntimeError("prefix changed before extension")
            extra = [k for k in scope if k not in self.required]
            with _temporary(self.db, "extras"):
                store.materialize(self.db, self.task, extra)
                result = self._execute(scope, self.required + extra)
            if self.prefix != store.state(self.db):
                raise RuntimeError("extension leaked into prefix")
            kind = "prefix" if initial else "extension"
            charged = result["log"] if initial else result["log"][len(self.required):]

        self.trace.append(dict(scope=scope, log=charged, kind=kind, queries=len(result["reads"])))
        self.cache[key] = result
        return result

    def tryout(self, scope):
        result = self.check(scope)
        ok = result["reads"] == self.reference
        row = dict(kind="trial" if self.tests else "anchor", ok=ok, **result)
        self.tests.append(row)
        if not scope:  # Only the prefix probe may test a no-op.
            return None
        return replace((passed if ok else rejected)(tuple(scope)),
                       evidence={"snapshot": result["signature"], "receipt": store.sig(row)})

    def choose(self, method, limit):
        def plan(scope, route, **kw):
            if len(self.tests) != len(self.trace) or len(self.tests) > limit + 1:
                raise RuntimeError("invalid search accounting")
            return dict(method=method, scope=sorted(scope), route=route, tests=self.tests, **kw)

        if method == "Full":
            return plan(self.task["patch"], "all")
        domain = tuple(store.delta(self.task))
        if not domain:
            return plan([], "identical")
        ladder = RecoveryEnvelopeLadder((RecoveryEnvelope(
            "all", 0, domain, EnvelopeConstructionKind.BROAD_RECOVERABLE,
            {"coverage": "next_query_determined_during_execution"}, {"source": self.start},
        ),))
        anchor = acquire_sufficient_anchor(ladder, self.tryout)
        if not anchor.anchor_scope or len(self.tests) != 1 or not self.tests[0]["ok"]:
            raise RuntimeError("broad anchor not established")

        if self.required == list(domain):
            return plan(domain, "all_required")
        self.tryout(self.required)
        if self.tests[-1]["ok"]:
            return plan(self.required, "lower_bound")
        if method == "TraceGuard":
            return plan(domain, "fallback_full")

        free = tuple(k for k in domain if k not in self.required)
        contracted = contract_sufficient_anchor(
            anchor, self.tryout, free, budget=limit + 1 - len(self.tests),
            non_removable_units=tuple(self.required),
        )
        if not contracted.known_sufficient or contracted.termination_reason not in (
            ContractionTermination.COMPLETE, ContractionTermination.SEARCH_BUDGET_EXHAUSTED,
        ):
            raise RuntimeError("invalid or indeterminate contraction")
        return plan(contracted.selected_scope, "contract" if contracted.certificate.issued else "budget",
                    cert=asdict(contracted.certificate), termination=contracted.termination_reason.value,
                    pinned=self.required)


def recover(
    old: Mapping[str, dict],
    patch: Mapping[str, dict],
    first: str,
    continuations: Sequence[str] | Callable[[list[dict]], Sequence[str]],
    *,
    method: str = "MSCR",
    limit: int = 6,
    protected: Mapping[str, str] | None = None,
) -> dict:
    """Recover versioned documents in an isolated in-memory SQLite database.

    Each document needs string fields "title" and "text". Supply follow-up queries
    as strings in a sequence or a one-shot callback given the full first read.
    The returned plan, trace and receipt distinguish trial and committed writes.
    Pass method="TraceGuard" to disable deletion search or "Full" to apply all
    updates. The limit counts probes after the broad anchor, including cache hits.
    """
    if method not in ("MSCR", "TraceGuard", "Full"):
        raise ValueError("unknown recovery method")
    if type(limit) is not int or limit < 1:
        raise ValueError("limit must allow at least one post-anchor probe")
    if not isinstance(first, str):
        raise ValueError("first must be a query string")
    fields = dict(protected or {})
    if "first" in fields and fields["first"] != first:
        raise ValueError("conflicting protected first query")
    fields["first"] = first
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in fields.items()):
        raise ValueError("protected fields must have string keys and values")
    task = dict(old=deepcopy(dict(old)), patch=deepcopy(dict(patch)), protected=fields)
    for items in (task["old"], task["patch"]):
        for k, doc in items.items():
            if (not isinstance(k, str) or not k or not isinstance(doc, dict)
                    or not all(isinstance(doc.get(f), str) for f in ("title", "text"))):
                raise ValueError("expected nonempty document keys and string title/text fields")

    with closing(sqlite3.connect(":memory:")) as db:
        store.initialize(db, task)
        readers = _Readers(first, continuations)
        branch = _JointSearch(db, task, readers)
        with _temporary(db, "isolated_search"):
            plan = branch.choose(method, limit)
        if db.in_transaction or store.state(db) != branch.start:
            raise RuntimeError("trial leaked into checkpoint")

        db.execute("BEGIN")
        try:
            scope = plan["scope"]
            store.materialize(db, task, scope)
            receipt = store.receipt(db, task, scope, scope)
            reads, docs = readers.observe(db)
            if branch.reference is not None and reads != branch.reference:
                raise RuntimeError("final reads differ from the anchor")
            if dict(db.execute("SELECT k,v FROM protected")) != fields:
                raise RuntimeError("protected state changed")
            db.commit()
        except BaseException:
            db.rollback()
            raise

        return dict(plan=plan, trace=branch.trace, checkpoint=branch.start, reads=reads,
                    receipt=receipt, application_hash=store.state(db), mandatory=branch.required,
                    documents=docs)
