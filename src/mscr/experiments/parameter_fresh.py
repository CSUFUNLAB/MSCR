"""Generate new initial and recovery calls for the parameter-submission experiment."""
import argparse
from collections import Counter, defaultdict
from contextlib import nullcontext
import gzip
import json
from pathlib import Path

from .. import candidate, host
from ..candidate_impl import protocol
from . import initial, policies, supplement
from . import supplement_arguments as arguments
from .backend import LocalModel, parsed
from .upstream import Controllers


def fresh_row(task, model):
    """Keep only fields available before the first model call."""
    row = {name: task[name] for name in ('key', 'dataset', 'fields', 'public', 'revision')}
    row.update(model=model, start=model)
    return row


def start(row, backend):
    op = row['public']['operation']
    world = supplement.Acknowledgements(op, row['revision'], row['fields'])
    registry = host.Directory({op: ('__submission__', {})}, [op])
    fields = {h: dict(kind='enum' if f['values'] else 'text', description=f['description'],
                      grammar='literal', ops=['equal_to'], values=f['values'])
              for h, f in row['fields'].items()}
    context = (candidate.Catalog({op: fields}, registry), world, {})
    row['initial'] = initial.create(row, context, backend=backend)
    return supplement.build(row)


def proposal(row, method, context, backend, controllers=None):
    if method != 'MSCR':
        return policies.generate(row, method, context, backend=backend, controllers=controllers)
    catalog, world, _ = context
    j, base = row['public'], row['initial']
    calls = policies.Calls(row, method, backend=backend)

    def ask(stage, frame, request):
        return parsed(calls(stage, 'act', request))

    packet = arguments.recover(j, base, world.fields, ask, world.query, 'both')
    packet = protocol.attach(packet, calls.bills, catalog.registry, j)
    if not arguments.validate(j, base, world.fields, packet, 'both'):
        raise ValueError('Argument reconciliation failed')
    return packet


def execute(task, methods, backend, controllers=None):
    row = fresh_row(task, backend.model)
    ctx = start(row, backend)
    base = row['initial']
    outcomes = {}
    for method in methods:
        packet = proposal(row, method, ctx, backend, controllers)
        accepted = supplement.publish(row['public'], base, packet, ctx)
        bills = packet.get('all_bills', packet['bills'])
        outcomes[method] = dict(pair=packet['pair'], accepted=accepted, calls=len(bills),
                                tokens=sum(b['tokens'] for b in bills))
    return dict(key=row['key'], dataset=row['dataset'], before=base['pair'], runs=outcomes)


def summarize(root, output, attempts, methods):
    with gzip.open(root / 'parameter_reference.json.gz', 'rb') as stream:
        labels = json.load(stream)
    totals = defaultdict(Counter)
    sources = defaultdict(Counter)
    rows = []
    for trial in attempts:
        key, source = trial['key'], trial['dataset']
        target = labels.pop(key)
        for method, run in trial['runs'].items():
            metrics = supplement.score(trial['before'], run, target)
            totals[method].update(metrics)
            if method == 'MSCR':
                sources[source].update(metrics)
            rows.append(dict(key=key, dataset=source, method=method, **metrics, calls=run['calls']))
    supplement._write(output / 'parameter.csv', [
        dict(method=supplement.SHORT.get(k, k), **totals[k]) for k in methods
    ])
    if sources:
        supplement._write(output / 'parameter_sources.csv', [
            dict(dataset=k, **{name: v for name, v in c.items() if name != 'tokens'})
            for k, c in sorted(sources.items(), key=lambda item: -item[1]['windows'])
        ])
    supplement._write(output / 'parameter_trials.csv', rows)


def run(root, output, methods, backend, *, controllers=None, limit=None):
    if not methods or len(set(methods)) != len(methods) or set(methods) - set(supplement.METHODS):
        raise ValueError('Choose distinct supported methods')
    if limit is not None and limit < 1:
        raise ValueError('Limit must be positive')
    if set(methods) & policies.AUTHOR and controllers is None:
        raise ValueError('Pinned checkouts are required for author controllers')
    root, output = Path(root), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()) or backend.calls:
        raise ValueError('Use an empty destination and a fresh backend')
    config = dict(model=backend.model, methods=methods, limit=limit, controllers=controllers is not None)
    (output / 'run.json').write_text(json.dumps(config, indent=2), encoding='utf8')
    attempts = []
    with gzip.open(root / 'parameters.jsonl.gz', 'rb') as tasks, \
            gzip.open(output / 'calls.private.jsonl.gz', 'xt', encoding='utf8') as calls:
        for line in tasks:
            task = json.loads(line)
            result = execute(task, methods, backend, controllers)
            attempts.append(result)
            print(json.dumps(dict(**result, calls=backend.calls)), file=calls)
            backend.calls.clear()
            if len(attempts) == limit:
                break
    if not attempts:
        raise ValueError('Empty input')
    summarize(root, output, attempts, methods)
    return dict(windows=len(attempts), attempts=len(attempts) * len(methods))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--input', type=Path, required=True)
    cli.add_argument('--output', type=Path, required=True)
    cli.add_argument('--model', required=True)
    cli.add_argument('--server', required=True, help='Local llama.cpp-compatible server')
    cli.add_argument('--controllers', type=Path)
    cli.add_argument('--limit', type=int)
    cli.add_argument('--methods', nargs='+', choices=supplement.METHODS, default=supplement.METHODS)
    args = cli.parse_args()
    if not __debug__:
        cli.error('Disable Python optimization to preserve assertions')
    worker = Controllers(args.controllers) if args.controllers else nullcontext()
    with worker as controller:
        print(json.dumps(run(args.input, args.output, args.methods, LocalModel(args.server, args.model),
                             controllers=controller, limit=args.limit)))
