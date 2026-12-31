"""CDQ and exact or readback-based recovery on a two-query SQLite host."""
import hashlib
import json
import sqlite3
from dataclasses import dataclass


def seal(obj):
  data = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
  return hashlib.sha256(data.encode()).hexdigest()


def fields(before, goal):
  return sorted(set().union(*(z[s] for z in (before, goal) for s in 'ab')))


def changes(before, goal):
  return {(s, k) for s in 'ab' for k in before[s].keys() | goal[s].keys()
          if before[s].get(k) != goal[s].get(k)}


def expand(direct, links):
  return direct | {('b', k) for s, k in direct if s == 'a' and k in links}


def exact(before, goal, linked):
  # A new parent value may require a child override even for an unchanged child.
  edits = {p for p in changes(before, goal) if p[0] == 'a'}
  return frozenset(edits | {('b', k) for k in fields(before, goal)
      if (goal['a'] if k in linked else before['b']).get(k) != goal['b'].get(k)})


class Store:
  def __init__(self, old, target, linked, keys):
    self.before, self.new = old, target
    self.links = {k for k in fields(old, target)
                  if linked and k in keys and old['a'].get(k) == old['b'].get(k)}
    self.direct = changes(old, target)
    self.extended = expand(self.direct, self.links)
    self.full = self.extended | {(s, k) for s in 'ab' for k in old[s].keys() | target[s].keys()}
    db = self.con = sqlite3.connect(':memory:')
    db.executescript("""
      CREATE TABLE cell(pos TEXT,k TEXT,val TEXT,PRIMARY KEY(pos,k));
      CREATE TABLE ops(num INTEGER PRIMARY KEY,pos TEXT,k TEXT);
      CREATE TABLE guard(val TEXT);
      INSERT INTO guard VALUES('unchanged');
      CREATE TRIGGER guardcell AFTER UPDATE ON guard BEGIN
        INSERT INTO ops(pos,k) VALUES ('protected','guard');
      END;
    """)
    db.executemany('INSERT INTO cell VALUES(?,?,?)',
        ((s,k,v) for s in 'ab' for k,v in old[s].items() if s == 'a' or k not in self.links))
    db.commit()
    for op, row in [('INSERT','NEW'), ('UPDATE','NEW'), ('DELETE','OLD')]:
      db.execute(f"""CREATE TRIGGER log_{op} AFTER {op} ON cell BEGIN
        INSERT INTO ops(pos,k) VALUES ({row}.pos,{row}.k); END;""")
    assert self.inspect() == old
    self.enter = self.snapshot()

  def close(self):
    self.con.close()

  def inspect(self):
    a = dict(self.con.execute("SELECT k,val FROM cell WHERE pos='a'"))
    b = {k:a[k] for k in self.links if k in a}
    for k, v in self.con.execute("SELECT k,val FROM cell WHERE pos='b'"):
      if v is None:
        b.pop(k, None)
      else:
        b[k] = v
    return dict(a=a, b=b)

  def snapshot(self):
    return seal([list(self.con.execute(q)) for q in (
        'SELECT * FROM cell ORDER BY pos,k', 'SELECT * FROM guard', 'SELECT * FROM ops ORDER BY num')])

  def write(self, plan):
    for s, k in plan:
      v = self.new[s].get(k)
      if v is None and not (s == 'b' and k in self.links):
        self.con.execute('DELETE FROM cell WHERE pos=? AND k=?', (s, k))
      else:
        self.con.execute('INSERT OR REPLACE INTO cell VALUES(?,?,?)', (s, k, v))

  def receipt(self):
    return list(self.con.execute('SELECT pos,k FROM ops ORDER BY num'))


@dataclass(frozen=True)
class Fact:
  consumer: str
  field: str
  source: str
  version: str


@dataclass(frozen=True)
class Log:
  epoch: str
  rows: tuple


@dataclass(frozen=True)
class Authority:
  epoch: str
  root: str
  allowed: frozenset
  isolated: bool = True
  field_local: bool = True
  can_observe: bool = True


@dataclass(frozen=True)
class Domain:
  positions: frozenset
  sources: frozenset | None


def fact(epoch, s, k, src, view):
  return Fact(s, k, src, seal([epoch, src, k, k in view[src], view[src].get(k)]))


def root(epoch, rows):
  return seal([epoch, sorted((r.consumer,r.field,r.source,r.version) for r in rows)])


def capture(st, pin):
  if type(st) is not Store or not __debug__ or st.snapshot() != st.enter or st.inspect() != st.before:
    raise RuntimeError('unverified checkpoint')
  epoch = seal([pin, st.enter, sorted(st.full)])
  cells = {(s,k):v for s,k,v in st.con.execute('SELECT * FROM cell')}
  rows = []
  for s in 'ab':
    for k in fields(st.before, st.new):
      src = 'a' if s == 'b' and k in st.links else s
      if (s != src and (s,k) in cells) or st.before[s].get(k) != cells.get((src,k)):
        raise RuntimeError('inconsistent source')
      rows.append(fact(epoch, s, k, src, st.before))
  grant = Authority(epoch, root(epoch, rows), frozenset(st.full))
  return grant, Log(epoch, tuple(rows))


def qualify(authority, log, before, goal):
  if not authority.isolated or not authority.field_local:
    raise PermissionError('unsupported adapter')
  wanted = {(s,k) for k in fields(before, goal) for s in 'ab'}
  if not authority.allowed <= wanted:
    raise PermissionError('non-cell operation')
  if any(not isinstance(v, str) for z in (before,goal) for s in 'ab' for v in z[s].values()):
    raise ValueError('expected string cells')
  broad = Domain(authority.allowed, None)
  if not isinstance(log, Log) or log.epoch != authority.epoch:
    return broad
  linked = set()
  for r in log.rows:
    if not isinstance(r, Fact):
      return broad
    s, k, src = r.consumer, r.field, r.source
    if ((s,k) not in wanted or src not in ('a',s) or before[s].get(k) != before[src].get(k)
        or r != fact(log.epoch,s,k,src,before)):
      return broad
    wanted.remove((s,k))
    if s != src:
      linked.add(k)
  if wanted or root(log.epoch, log.rows) != authority.root:
    return broad
  upper = expand(changes(before, goal), linked)
  if not upper <= authority.allowed:
    raise PermissionError('scope exceeds grant')
  return Domain(frozenset(upper), frozenset(linked))


class Executor:
  def __init__(self, st, grant):
    self.st, self.grant = st, grant

  def execute(self, plan, *, fault=''):
    st = self.st
    if not plan <= self.grant.allowed:
      raise PermissionError('outside authorization')
    if st.snapshot() != st.enter:
      raise RuntimeError('state changed')
    db, ops = st.con, sorted(plan)
    db.execute('SAVEPOINT experiment')
    try:
      st.write(ops[1:] if fault == 'omit' else ops[:1]+ops if fault == 'repeat' else ops)
      if fault == 'outside':
        db.executemany('UPDATE guard SET val=?', [('transient',), ('unchanged',)])
      view, writes = st.inspect(), st.receipt()
      if writes != ops or list(db.execute('SELECT val FROM guard')) != [('unchanged',)]:
        raise RuntimeError('receipt or guard mismatch')
      errors = ['wrong_'+s.upper() for s in 'ab' if view[s] != st.new[s]]
      if view != st.inspect() or bool(errors) != (view != st.new):
        raise RuntimeError('inconsistent readback')
      return dict(ok=not errors, reasons=errors, received=writes,
                  after=seal(view), same_content=not errors), view
    finally:
      db.execute('ROLLBACK TO experiment')
      db.execute('RELEASE experiment')
      if st.snapshot() != st.enter:
        raise RuntimeError('trial leaked')


def readback(st, grant, trials):
  parents = {k for s,k in st.direct if s == 'a'}
  if not parents:
    return st.direct, 'unchanged_parent'
  base = {(s,k) for s,k in st.direct if s == 'a' or k not in parents}
  rec, view = Executor(st, grant).execute(base)
  residual = changes(view, st.new)
  if (any(s != 'b' or k not in parents for s,k in residual)
      or not residual <= grant.allowed - base or rec['ok'] == bool(residual)):
    raise PermissionError('invalid child residual')
  trials.append(dict(received=list(map(list, rec['received'])), ok=rec['ok'],
                     after=rec['after'], required=list(map(list, sorted(residual)))))
  return base | residual, 'isolated_read'


def select(st, pin, arm='full', *, declarations=True):
  if not pin or arm not in ('full','no_cdq','no_etac','no_search'):
    raise ValueError('invalid pin or method')
  grant, log = capture(st, pin)
  if not (grant.isolated and grant.field_local and grant.can_observe):
    raise PermissionError('unsupported host')
  if arm == 'no_cdq':
    domain = Domain(grant.allowed, None)
  else:
    domain = qualify(grant, log if declarations else None, st.before, st.new)
  trials = []
  if arm == 'no_etac':
    ops, route = domain.positions, 'apply_bound'
  elif domain.sources is not None:
    ops, route = exact(st.before, st.new, domain.sources), 'declared_direct'
  elif arm == 'no_search':
    raise PermissionError('unverified dependencies')
  else:
    ops, route = readback(st, grant, trials)
  if not ops <= domain.positions <= grant.allowed:
    raise PermissionError('selection exceeds grant')
  if st.snapshot() != st.enter or st.inspect() != st.before:
    raise RuntimeError('probe escaped rollback')
  plan = sorted(ops)
  return dict(ops=plan, authorized=sorted(domain.positions), positions=len(domain.positions),
              tests=len(trials), temp=sum(len(t['received']) for t in trials), writes=len(plan),
              a=sum(s == 'a' for s,k in plan), b=sum(s == 'b' for s,k in plan), route=route,
              trials=trials, log=seal(plan), history=seal(trials))
