"""Portable read-only service adapters for the frozen record-set protocol.

Each query runs on projected source tables. No stored candidate results or
reference answers enter service evaluation.
"""
from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
import json
import re
import unicodedata

from ..host import digest


def normalize(value):
    return "".join(unicodedata.normalize("NFKC", str(value)).casefold().split())


def _index(mode, rows):
    out = defaultdict(set)
    for uid, row in rows.items():
        for key, value in row.items():
            choices = value if mode == "array" and isinstance(value, list) else [value]
            for term in choices:
                out[key, term if mode == "lower" else normalize(term)].add(uid)
    return out


def _bounds(column, value):
    if column.get("mode") == "floor":
        found = re.match(r"\d(?:\.\d)?", value)
        return (float(found[0]), None) if found else None
    interval = re.match(r"(\d+)-(\d+)", value)
    if interval:
        return int(interval[1]), int(interval[2])
    prefix = re.match(r"\d+", value)
    if not prefix:
        if value == "免费":
            return 0, 0
        if value == "不免费":
            return 1, None
        return None, None
    amount = int(prefix[0])
    if "以上" in value:
        return amount, None
    return (None, amount) if "以下" in value else (amount, amount)


def _range_match(value, bounds):
    low, high = bounds
    if value is None and (low is not None or high is not None):
        return False
    lo = float("-inf") if low is None else low
    hi = float("inf") if high is None else high
    return lo <= value <= hi


def _cross_match(row, filters):
    for key, (kind, expected) in filters.items():
        value = row.get(key)
        if kind == "range":
            if not _range_match(value, expected):
                return False
        elif value is None:
            return False
        elif kind in ("list", "entity"):
            parts = expected.split(" ") if kind == "list" else [expected]
            if any(not any(x in element for element in value) for x in parts if x):
                return False
        elif expected not in value:
            return False
    return True


def _cross_search(fields, rows, args):
    filters = {}
    for key, raw in args.items():
        if not raw:
            continue
        column = fields[key]
        kind = column["kind"]
        if column["identity"]:
            # A name lookup overrides other filters in this service.
            filters = {key: (kind, raw)}
            break
        value = _bounds(column, raw) if kind == "range" else raw
        if value is not None:
            filters[key] = (kind, value)
    hits = [uid for uid, row in rows.items() if _cross_match(row, filters)]
    return sorted(hits), hits[:3]


def _predicate(raw, aliases):
    m = re.fullmatch(r"(?:api\.)?(one_of|at_least|less_than|not|equal_to)\((.+)\)",
                     raw.strip(), flags=re.IGNORECASE)
    operator = m[1].lower() if m else "equal_to"
    value = (m[2] if m else raw).strip()
    if operator == "one_of":
        options = [v.strip() for v in value.split(",")]
        if not all(options):
            raise ValueError("empty option")
        return operator, [aliases.get(v, v) for v in options]
    if value.isdecimal() and len(value) < 15:
        return operator, int(value)
    return operator, aliases.get(value, value)


def _bi_match(value, operator, target):
    options = value if isinstance(value, list) else [value]
    if operator == "equal_to":
        return target in options
    if operator == "not":
        return target not in options
    if operator == "one_of":
        return any(item in target for item in options)
    comparable = (item for item in options if type(item) is type(target))
    if operator == "at_least":
        return any(item >= target for item in comparable)
    return any(item < target for item in comparable)


def _bi_search(table, args, aliases):
    if not set(table["required"]) <= args.keys():
        raise ValueError("missing required filter")
    predicates = [(k, *_predicate(value, aliases)) for k, value in args.items()]
    rows = table["rows"]
    ids = sorted(uid for uid, row in rows.items()
                 if all(_bi_match(row.get(k), op, target) for k, op, target in predicates))
    # The original response displays the best rated match, ties by ascending ID.
    selected = min(ids, key=lambda k: (-rows[k]["rating"], int(k))) if ids else None
    return ids, [rows[selected]["name"]] if ids else []


class World:
    """An isolated record-set service reconstructed from a catalog snapshot."""

    def __init__(self, service):
        self.tables = service["tables"]
        self.labels = service["display"]
        self.mapping = service["aliases"]
        self.fields = service["fields"]
        self.domains = {op: set(cols) for op, cols in self.fields.items()}
        self.indices = {}
        self._read = lru_cache(maxsize=12000)(self._execute)

    def inputs(self, operation):
        return deepcopy(self.fields[operation])

    def query(self, operation, args):
        if operation not in self.domains or not isinstance(args, dict):
            raise ValueError("invalid operation")
        if not set(args) <= self.domains[operation] or any(not isinstance(x, str) for x in args.values()):
            raise ValueError("invalid query arguments")
        packed = json.dumps(args, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return deepcopy(self._read(operation, packed))

    def _execute(self, op, packed):
        args = json.loads(packed)
        table = self.tables[op]
        mode = table["mode"]
        rows = table["rows"]
        ok = True
        if mode in ("exact", "lower", "array"):
            if op not in self.indices:
                self.indices[op] = _index(mode, rows)
            selected = set(rows)
            for h, value in args.items():
                term = value.strip().lower() if mode == "lower" else normalize(value)
                selected.intersection_update(self.indices[op].get((h, term), ()))
            ids = sorted(selected)
            shown = [self.labels[op][1][i] for i in ids[:3]]
        elif mode in ("cross", "bi"):
            try:
                if mode == "cross":
                    ids, shown = _cross_search(self.fields[op], rows, args)
                else:
                    ids, shown = _bi_search(table, args, self.mapping)
            except (ValueError, TypeError, OverflowError, IndexError):
                ok, ids, shown = False, [], []
        else:
            raise ValueError("unknown service contract")
        version = digest([table["revision"], op, args, ids, shown, ok])
        view = dict(tool=op, ok=ok, count=len(ids), shown=shown)
        return dict(ok=ok, ids=ids, version=version, view=view)
