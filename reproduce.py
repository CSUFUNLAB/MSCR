"""Offline transaction and retrieval checks. Run with Python 3.12."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
from mscr import audit, candidate, host, search

if not __debug__:
    raise SystemExit('Enable assertions')


class Catalog:
    def query(self, op, args):
        return dict(ok=True, ids=[args['color']], version=host.digest(args), view={'tool': op})


db = Catalog()
j = dict(operation='find', question='User: Blue', follow='User: Red', announcement='')
directory = host.Directory({'find': ('name', {'r': 'Rose'})}, ['find'])
spec = dict.fromkeys('ab', host.declaration('find', {k: dict(description=k, grammar='literal') for k in ('color','size')}))


def pair(a, b, size):
    return candidate.checkpoint(j, dict(a=dict(color=a, size=size), b=dict(color=b, size=size)), directory, db.query)


base = pair('red', 'red', 'S')
target = pair('blue', 'red', 'M')
target['notes'] = dict(referent=None)
pin = host.revision(spec, base['pair'])
for hook, ok in [(host.Transport(), True), (host.Commute(), True), (host.Transient(), False)]:
    result = host.apply(j, base, target, spec, pin, db, directory, host=host.READ_ONLY, transport=hook)
    assert result['published'] == ok
    tx = result['tx']
    assert result['after'] == tx['end' if ok else 'start']
    plan = result['choice']['ops']
    assert plan == [('a', 'color'), ('a', 'size'), ('b', 'color')]
    if isinstance(hook, host.Commute):
        assert plan != tx['ops']
    check = audit.audit(base['pair'], target['pair'], plan, tx,
                        {s: target['trace'][s]['event'] for s in 'ab'}, result['seen'], keys=['color','size'])
    assert check['ok'] == ok


def docs(*texts):
    return {k: dict(title='', text=v) for k, v in zip('abc', texts)}


old = docs('other', 'target target', 'red')
new = docs('target', 'changed', 'blue')
run = search.recover(old, new, 'target', ['unmatched'])
assert run['plan']['scope'] == ['a', 'b'] and run['plan']['cert']['issued']
print('PASS: child override, legal reorder, protected write rollback, retrieval contraction')
