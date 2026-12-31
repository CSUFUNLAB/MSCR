"""Generate and execute every requested policy per window, then score its output."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
import csv
import gzip
import json
from pathlib import Path
from .. import candidate, host
from . import assessment, datasets, dialogue, policies
from .backend import LocalModel
from .upstream import Controllers

METHODS = ('MSCR', *policies.BASELINES)
HOST_ABLATIONS = ('no_cdq','no_etac','no_search','no_harness')
KEYS = ('initial_a initial_b initial failed a b release matched fix harm rollback last_only last '
        'joint single preserved writes planned positions probes temp calls tokens queries service_reads '
        'process_invalid subsets feasible restricted needs_other helped_other').split()


def gz(root, folder, co):
    with gzip.open(root / folder / (co + '.json.gz')) as f:
        return json.load(f)


def prepared(path, co):
    if path:
        return {r['key']: r for r in datasets.read_tasks(path, co)}
    return {}


def sources(args, co):
    if args.mode == 'live':
        from . import initial
        for row in datasets.read_tasks(args.input, co):
            if args.force_model:
                row.update(model=args.force_model, start=args.force_model)
            ctx = datasets.build(row)
            row['initial'] = initial.create(row, ctx, backend=args.services[row['start']])
            yield row, ctx
    else:
        visible = prepared(args.prepared, co)
        fresh = gz(args.input, 'initial', co) if args.rebuild_start else None
        for row in dialogue.rows(args.input, co):
            if args.prepared:
                other = visible.pop(row['key'])
                for field in ('public', 'model', 'start', 'dataset'):
                    if row[field] != other[field]:
                        raise ValueError(('Prepared input mismatch', row['key'], field))
                row.update(other)
            ctx = dialogue.build(row)
            if fresh is not None:
                from . import initial
                new = initial.create(row, ctx, replay=fresh[row['key']])
                if new != row['initial']:
                    raise ValueError(('Initial checkpoint mismatch', row['key']))
                row['initial'] = new
            yield row, ctx
        if visible:
            raise ValueError('Unused source windows')


def execute(args, row, ctx, controllers, replies, role_cache):
    cat, world, aliases = ctx
    j, base = row["public"], row["initial"]
    spec = dict.fromkeys('ab', host.declaration(j['operation'], row['fields']))
    pin = host.revision(spec, base['pair'])
    model = args.services[row['model']] if args.mode == 'live' else None
    runs = {}
    starts = set()
    for method in args.methods:
        if method == 'MSCR':
            names = tuple(candidate.ARMS) if args.ablations else (method,)
        else:
            names = (method,)
        for name in names:
            if method != 'MSCR':
                p = policies.generate(row, name, ctx, controllers=controllers,
                                      backend=model, replay=replies)
            elif model:
                from . import live
                p = live.generate(row, name, ctx, backend=model, role_cache=role_cache)
            else:
                p = dialogue.generate(row, name, context=ctx)
            variants = ('full', *HOST_ABLATIONS) if name == 'MSCR' and args.ablations else ('full',)
            for arm in variants:
                result = host.apply(j, base, p, spec, pin, world, cat.registry,
                                    arm=arm, host=host.READ_ONLY)
                starts.add(result['tx']['start'])
                runs[name if arm == 'full' else arm] = p, result
    if len(starts) != 1:
        raise ValueError("Mismatched checkpoints")
    return runs, spec, pin


def references(args, co):
    path = args.prepared or (args.input if args.mode == 'live' else None)
    if path is None:
        return gz(args.input, 'reference', co)
    with (path / 'reference.jsonl').open(encoding='utf8') as f:
        return {r['key']:{s:r['reference'][s]['args'] for s in 'ab'}
                for r in map(json.loads, f)}


def block(args, co):
    use_cache = args.mode == 'replay' and any(m in policies.BASELINES for m in args.methods)
    responses = gz(args.input, 'responses', co) if use_cache else {}
    worker = Controllers(args.controllers) if args.controllers else nullcontext()
    role_cache, refs = {}, None
    n = 0
    with worker as ctl, (args.output / (co+'.csv')).open('x',newline='',encoding='utf8') as f:
        for row, ctx in sources(args, co):
            k = row['key']
            try:
                runs, spec, pin = execute(args, row, ctx, ctl, responses.get(k), role_cache)
                if refs is None:
                    refs = references(args, co)
                for r in assessment.evaluate(row, ctx, refs[k], runs, spec, pin, args.subsets):
                    if n == 0:
                        out = csv.DictWriter(f, fieldnames=list(r))
                        out.writeheader()
                    out.writerow(r)
                    n += 1
            except Exception as exc:
                raise RuntimeError(f"Failed at {co}/{k}") from exc
            if args.mode == 'live':
                with (args.output / (co+'.private.jsonl')).open('a',encoding='utf8') as ledger:
                    for name, model in args.services.items():
                        if model.calls:
                            print(json.dumps(dict(key=k,model=name,calls=model.calls)), file=ledger)
                            model.calls.clear()
            if len(refs) and n % (len(runs)*250) == 0:
                f.flush()
                print(co, n//len(runs), flush=True)
            if args.limit and n//len(runs) >= args.limit:
                break
    if not n:
        raise ValueError('Empty experiment')
    print(co, n, 'policy executions', flush=True)


def summarize(folder, cohorts):
    totals = defaultdict(Counter)
    for co in cohorts:
        with (folder / (co+'.csv')).open(encoding='utf8',newline='') as f:
            for r in csv.DictReader(f):
                counts = {k:int(r[k]) for k in KEYS}
                counts['windows'] = 1
                for col in ('all','dataset','model','source','start'):
                    totals[col, r.get(col,'all'), r['arm']].update(counts)
    with (folder / 'summary.csv').open('x', newline='', encoding='utf8') as f:
        w = csv.DictWriter(f, ['group','value','arm','windows',*KEYS,'recovery_pct',
                               'harm_pct','pass_pct','mean_writes','mean_calls','mean_tokens'])
        w.writeheader()
        for (g,v,m), d in sorted(totals.items()):
            def rate(x, y):
                return round(d[x]*100/d[y], 5) if d[y] else ''
            means = {'mean_'+k:round(d[k]/d['windows'],5) for k in ('writes','calls','tokens')}
            w.writerow(dict(group=g,value=v,arm=m,**d, recovery_pct=rate('fix','failed'),
                            harm_pct=rate('harm','initial'), pass_pct=rate('matched','windows'), **means))
            if g == 'all':
                print(m, 'fixed', d['fix'], 'harm', d['harm'], 'passed',d['matched'], 'writes',d['writes'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['replay','live'])
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--methods', nargs='+', choices=METHODS, default=METHODS)
    p.add_argument('--cohort', nargs='+', choices=dialogue.COHORTS)
    p.add_argument('--controllers', type=Path)
    p.add_argument('--limit', type=int, help='First N windows per cohort')
    p.add_argument('--workers', type=int, default=1)
    p.add_argument('--ablations', action='store_true')
    p.add_argument('--subsets', action='store_true')
    p.add_argument('--prepared', type=Path, help='Use rebuilt raw tasks and labels during replay')
    p.add_argument('--rebuild-start', action='store_true')
    p.add_argument('--server', action='append', default=[], help='model=http://127.0.0.1:8080/v1')
    p.add_argument('--force-model', choices=['qwen','large','phi'])
    a = p.parse_args()
    if not __debug__ or a.workers < 1 or (a.limit is not None and a.limit < 1):
        p.error('Use positive limits and a Python interpreter without -O')
    if len(set(a.methods)) != len(a.methods) or (a.cohort and len(a.cohort)!=len(set(a.cohort))):
        p.error('Duplicate method or cohort')
    if (a.subsets or a.ablations) and 'MSCR' not in a.methods:
        p.error('Include MSCR in the experiment')
    a.services = {}
    if a.mode == 'live':
        if a.prepared or a.rebuild_start or a.workers != 1:
            p.error('Live mode requires a prepared --input, one worker, no replay options')
        if set(a.methods) & policies.AUTHOR and not a.controllers:
            p.error('Live author methods require --controllers')
        for pair in a.server:
            name, url = pair.split('=',1)
            a.services[name] = LocalModel(url,name)
        if not a.services:
            p.error('Supply --server for local inference')
    elif a.server or a.force_model:
        p.error('Model options are only valid for live mode')
    if not a.cohort:
        if a.mode == 'live' or a.prepared:
            a.cohort = list(json.loads(((a.prepared or a.input)/'manifest.json').read_bytes())['cohorts'])
        else:
            a.cohort = dialogue.COHORTS
    a.output.mkdir(parents=True,exist_ok=True)
    if any(a.output.iterdir()):
        p.error('Use an empty output directory')
    options = {k:v for k,v in vars(a).items() if k not in ('services','input','prepared','controllers','output','server')}
    options.update(controllers=bool(a.controllers), prepared=bool(a.prepared), servers=sorted(a.services))
    (a.output/'run.json').write_text(json.dumps(options,indent=2),encoding='utf8')
    if a.workers > 1:
        with ProcessPoolExecutor(max_workers=min(a.workers,len(a.cohort))) as ex:
            jobs = [ex.submit(block, a, co) for co in a.cohort]
            for job in jobs:
                job.result()
    else:
        for co in a.cohort:
            block(a,co)
    summarize(a.output,a.cohort)
