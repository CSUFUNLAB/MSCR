"""Local synthetic regression test."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
from mscr import audit, candidate, host, search

if not __debug__:
  sys.exit('Enable assertions')

class DB:
  def query(self, op, args):
    return dict(ok=True, ids=[args['color']], version=host.digest(args), view={'tool':op})

db = DB()
j = dict(operation='find', question='Blue', follow='Red', announcement='')
reg = host.Directory({'find': ('name', {})}, ['find'])
keys = ['color','size']
fields = {k:dict(description=k,grammar='literal') for k in keys}
spec = dict.fromkeys('ab',host.declaration('find',fields))

def pair(color, size):
  p = dict(a=dict(color=color,size=size), b=dict(color='red',size=size))
  return candidate.checkpoint(j,p,reg,db.query)

base, goal = pair('red','S'), pair('blue','M')
goal['notes'] = dict(referent=None)
pin = host.revision(spec,base['pair'])
events = {s:goal['trace'][s]['event'] for s in 'ab'}
for hook, ok in [(host.Transport(),True),(host.Commute(),True),(host.Transient(),False)]:
  run = host.apply(j,base,goal,spec,pin,db,reg,host=host.READ_ONLY,transport=hook)
  tx, plan = run['tx'], run['choice']['ops']
  assert run['published'] == ok and run['after'] == tx['end' if ok else 'start']
  assert plan == [('a','color'),('a','size'),('b','color')]
  if isinstance(hook,host.Commute):
    assert plan != tx['ops']
  assert audit.audit(base['pair'],goal['pair'],plan,tx,events,run['seen'],keys=keys)['ok'] == ok

def docs(*items):
  return {k:dict(title='',text=t) for k,t in zip('abc',items)}

old = docs('other','target target','red')
patch = docs('target','changed','blue')
plan = search.recover(old,patch,'target',['unmatched'])['plan']
assert plan['scope'] == ['a','b'] and plan['cert']['issued']
print('PASS: inheritance, reorder, rollback, audit, contraction')
