"""Native two-record SQLite adapter and independent receipt audit for open questions.

The Store and audit logic come from the original transaction and Harness modules.
Each task owns an in-memory frozen database, with a separate copy per branch.
"""
import json
import sqlite3

from ..contracts import op_check, decision, combine, deny, need
from .retrieval_io import dump, h, sig as digest, require

class Store:
    """Two-record SQLite store. Under a live link a missing child inherits the parent, while an explicit null shadows that binding."""

    def __init__(self, old, target, linked, keys):
        self.before = old
        self.new = target
        self.names = sorted(set().union(*(set(z[s]) for z in [old, target] for s in 'ab')))
        self.links = {i for i in self.names if i in keys and linked and (old['a'].get(i) == old['b'].get(i))}
        self.expected = {s: dict(target[s]) for s in 'ab'}
        self.con = sqlite3.connect(':memory:')
        self.con.executescript("\n        CREATE TABLE cell(pos TEXT, k TEXT, val TEXT, PRIMARY KEY(pos,k));\n        CREATE TABLE ops(num INTEGER PRIMARY KEY,pos TEXT,k TEXT);\n        CREATE TABLE guard(val TEXT);\n        INSERT INTO guard VALUES('unchanged');\n        ")
        for s in 'ab':
            for h, v in old[s].items():
                if s == 'b' and h in self.links:
                    continue
                self.con.execute('INSERT INTO cell VALUES(?,?,?)', (s, h, v))
        self.con.executescript("\n        CREATE TRIGGER addcell AFTER INSERT ON cell BEGIN INSERT INTO ops(pos,k) VALUES (NEW.pos,NEW.k);END;\n        CREATE TRIGGER updatecell AFTER UPDATE ON cell BEGIN INSERT INTO ops(pos,k) VALUES (NEW.pos,NEW.k);END;\n        CREATE TRIGGER cutcell AFTER DELETE ON cell BEGIN INSERT INTO ops(pos,k) VALUES (OLD.pos,OLD.k);END;\n        CREATE TRIGGER guardcell AFTER UPDATE ON guard BEGIN INSERT INTO ops(pos,k) VALUES ('protected','guard');END;\n        ")
        assert self.inspect() == old
        self.direct = {(s, i) for s in 'ab' for i in self.names if old[s].get(i) != target[s].get(i)}
        self.extended = self.direct | {('b', i) for s, i in self.direct if s == 'a' and i in self.links}
        self.full = self.extended | {(s, i) for s in 'ab' for i in set(old[s]) | set(target[s])}
        self.optimal = {('a', i) for s, i in self.direct if s == 'a'} | {('b', i) for i in self.names if (target['a'].get(i) if i in self.links else old['b'].get(i)) != target['b'].get(i)}
        self.trials = []
        self.enter = self.snapshot()

    def inspect(self):
        a = {k: v for k, v in self.con.execute("SELECT k,val FROM cell WHERE pos='a'")}
        b = {k: a[k] for k in self.links if k in a}
        for k, v in self.con.execute("SELECT k,val FROM cell WHERE pos='b'"):
            if v is None:
                b.pop(k, None)
            else:
                b[k] = v
        return dict(a=a, b=b)

    def snapshot(self):
        return digest([list(self.con.execute('SELECT * FROM cell ORDER BY pos,k')), list(self.con.execute('SELECT * FROM guard')), list(self.con.execute('SELECT * FROM ops ORDER BY num'))])

    def execute(self, scope, probe=False, fault=''):
        """Check physical receipts and readback on an isolated savepoint."""
        self.con.execute('SAVEPOINT candidate')
        plan = sorted(scope)
        for n, (s, k) in enumerate(plan):
            v = self.new[s].get(k)
            if fault == 'omit' and n == 0:
                continue
            if v == None and (not (s == 'b' and k in self.links)):
                self.con.execute('DELETE FROM cell WHERE pos=? AND k=?', (s, k))
            else:
                self.con.execute('INSERT OR REPLACE INTO cell VALUES(?,?,?)', (s, k, v))
            if fault == 'repeat' and n == 0:
                self.con.execute('INSERT OR REPLACE INTO cell VALUES(?,?,?)', (s, k, v))
        if fault == 'outside':
            for v in ['transient', 'unchanged']:
                self.con.execute('UPDATE guard SET val=?', (v,))
        after = self.inspect()
        writes = list(self.con.execute('SELECT pos,k FROM ops ORDER BY num'))
        reasons = []
        if writes != plan or set(writes) - self.full:
            reasons.append('receipt')
        if self.con.execute('SELECT val FROM guard').fetchone()[0] != 'unchanged':
            reasons.append('protected')
        if after['a'] != self.new['a']:
            reasons.append('wrong_A')
        if after['b'] != self.new['b']:
            reasons.append('wrong_B')
        if reasons or probe:
            self.con.execute('ROLLBACK TO candidate')
            assert self.snapshot() == self.enter
        self.con.execute('RELEASE candidate')
        return dict(ok=not reasons, reasons=reasons, received=writes, after=digest(after), same_content=after == self.new)

    def deletion(self):
        """Probe only inherited child cells with a changed parent. Every other changed cell has one writer."""
        scope = set(self.extended)
        for s, k in sorted(self.extended):
            if s != 'b' or k not in self.links or ('a', k) not in scope:
                continue
            trial = scope - {(s, k)}
            r = self.execute(trial, True)
            self.trials.append(dict(drop=(s, k), **r))
            if r['ok']:
                scope = trial
        return scope

    def close(self):
        self.con.close()

def signature(cells, ops):
    return digest([sorted(((s, k, v) for (s, k), v in cells.items())), [('unchanged',)], [(i, s, k) for i, (s, k) in enumerate(ops, 1)]])

def derive(before, pair, keys, full=False):
    """Compute permitted materializations independently of the receipt.

    A live inherited B needs no explicit cell. A NULL shadow hides a live value.
    """
    names = set().union(*(p[s].keys() for p in (before, pair) for s in 'ab'))
    linked = {k for k in keys if before['a'].get(k) == before['b'].get(k)}
    cells = {(s, k): v for s in 'ab' for k, v in before[s].items() if s == 'a' or k not in linked}
    start = signature(cells, [])
    ops = []
    for s in 'ab':
        for k in sorted(names):
            inherit = s == 'b' and k in linked
            visible = cells.get((s, k), cells.get(('a', k)) if inherit else None)
            target = pair[s].get(k)
            must = k in before[s] or k in pair[s] or (inherit and before['a'].get(k) != pair['a'].get(k)) if full else visible != target
            if must:
                if target is None and (not inherit):
                    cells.pop((s, k), None)
                else:
                    cells[s, k] = target
                ops.append((s, k))
    return (ops, cells, start)

def audit_log(before, proposal, keys, manifest, *, full=False, grant=None, ordered=()):
    """Check the actual snapshot digest, not the digest of a canonical sort.

    The caller must verify the authenticated archive or use a live trusted Store.
    This check alone cannot authenticate self-reported receipts.
    """
    try:
        if any((set(z[s]) - keys for z in (before, proposal) for s in 'ab')):
            return deny('undeclared_field')
        need_fields = {'committed', 'received', 'final', 'start', 'end'}
        if not need_fields <= manifest.keys():
            return need('incomplete_transaction')
        required, cells, start = derive(before, proposal, keys, full)
        if type(manifest['committed']) is not bool:
            return need('no_commit_status')
        observed = manifest['received']
        if not isinstance(observed, (list, tuple)) or any((not isinstance(o, (list, tuple)) or len(o) != 2 or (not all((isinstance(x, str) for x in o))) for o in observed)):
            return need('malformed_operations')
        ops = list(map(tuple, observed))
        cap = set(required) if grant is None else set(required) & set(grant)
        verdict = op_check(required, ops, cap, ordered)
        failures = []
        if manifest['start'] != start:
            failures.append('checkpoint_digest')
        ship = manifest['committed']
        if manifest['end'] != (signature(cells, ops) if ship else start):
            failures.append('observed_log_digest')
        if manifest['final'] != (proposal if ship else before):
            failures.append('readback')
        return combine(verdict, decision(failures))
    except (KeyError, ValueError, IndexError, TypeError, AttributeError):
        return need('malformed_transaction')


def get(con,vid):
    row=con.execute('SELECT payload FROM asset WHERE version=?',(vid,)).fetchone()
    if not row or h(row[0])!=vid:raise ValueError('source address mismatch')
    return row[0]

def keys(z):
    return set(z["a"]) | set(z["b"])


def view(q, body):
    return "Task:\n" + q + ("\nReference material (may be incomplete or irrelevant):\n" + body if body else "")


def create(t, doc, fresh, receipt):
    require(__debug__, "run the original SQLite assertions without -O")
    base = doc["initial"]
    old = view(t["q"], doc["text"])
    require(h(old) == base["a"]["source"] == base["b"]["source"])
    st = Store(base, base, True, keys(base))
    db = st.con
    db.executescript("""
        CREATE TABLE asset(version TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE checkpoint(k TEXT PRIMARY KEY, payload TEXT NOT NULL);
    """)
    db.execute("INSERT INTO asset VALUES(?,?)", (h(old), old))
    db.executemany("INSERT INTO checkpoint VALUES(?,?)", [
        ("task", t["q"]), ("resume", "evidence_scout"), ("prior", dump(doc["calls"])),
        ("source_manifest", dump(doc["sources"])), ("input", h(dump(doc))),
    ])
    db.commit()
    require(not db.execute("SELECT * FROM ops").fetchall())
    t.update(_db=db, _old=h(old), _fresh=fresh, _receipt=receipt, _doc=doc)
    t.setdefault("checkpoint", digest(doc))


def openbase(t, expand=True):
    db = t["_db"]
    stamp = dict(db.execute("SELECT k,payload FROM checkpoint"))
    require(stamp["task"] == t["q"] and stamp["resume"] == "evidence_scout")
    require(stamp["input"] == digest(t["_doc"]))
    a = dict(db.execute("SELECT k,val FROM cell WHERE pos='a'"))
    b = dict(db.execute("SELECT k,val FROM cell WHERE pos='b'"))
    for key in ("source", "result"):
        b[key] = a[key]
    old = dict(a=a, b=b)
    require(old == t["_doc"]["initial"])
    prior = get(db, t["_old"])
    require(prior == view(t["q"], t["_doc"]["text"]))
    text = t["_fresh"] if expand else prior
    return old, text, t["_receipt"], dict(checkpoint=t["checkpoint"], old=h(prior), fresh=h(t["_fresh"]))


def branch(t, before, after, text):
    st = Store(before, after, True, keys(before))
    t["_db"].backup(st.con)
    require(st.snapshot() == st.enter and st.inspect() == before)
    st.con.execute("INSERT OR IGNORE INTO asset VALUES(?,?)", (h(text), text))
    st.con.commit()
    require(get(st.con, h(text)) == text)
    return st


def preview(t, old, a, text):
    expected = dict(a=a, b=dict(old['b'], result=a['result'], source=a['source']))
    st = branch(t, old, expected, text)
    try:
        r = st.execute(st.optimal)
        assert r['ok']
        obs = st.inspect()
        content = get(st.con, obs['b']['source'])
        assert obs == expected and content == text
        receipt = dict(begin=st.enter, end=st.snapshot(), before=h(dump(old)), received=r['received'], a=obs['a'], seen_result=obs['b']['result'], seen_source=obs['b']['source'], body=h(content))
        return (content, obs['a'], receipt)
    finally:
        st.close()

def finish(t, m, old, target, text, *, mode='normal', fault=''):
    st = branch(t, old, target, text)
    try:
        verify = bool(m == 'MSCR' and mode == 'normal' and any((s == 'a' and k in st.links for s, k in st.direct)))
        scope = st.full if m == 'Full' else st.optimal
        if verify:
            scope = st.deletion()
        if mode == 'expanded':
            scope = st.extended
        assert st.enter == st.snapshot()
        record = st.execute(scope, fault=fault)
        obs = dict(committed=record['ok'], received=record['received'], start=st.enter, end=st.snapshot(), final=st.inspect())
        if not fault:
            assert record['ok'] and obs['final'] == target
        return dict(obs=obs, plan=sorted(scope), expanded=len(st.extended), static=len(st.optimal), probes=st.trials, verify=verify)
    finally:
        st.close()
