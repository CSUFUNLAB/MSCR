"""Package frozen dialogue baseline responses, separate from the hidden grader.

Maintainer command. Give the original experiment tree as --archive. The
destination is a restricted local input directory outside any public checkout.
No precomputed arm scores or final proposals enter the replay inputs.
"""
import argparse
import gzip
import hashlib
import json
from collections import defaultdict
from pathlib import Path

COHORTS = dict(held='phase54', hist='phase54_history', extra='phase55/extend',
               rebuild='phase54_transfer')


def read(path):
    return json.loads(path.read_bytes())


def digest(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def write(path, obj):
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=5) as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))


def bridge(directory, keys):
    """Keep the upstream intervention response to each controller input.

    The prompt text is reconstructed from the public workflow at replay time.
    Model outputs and control signals stay distinct from the action payloads.
    """
    out = defaultdict(dict)
    for stage in 'ab':
        d = directory / stage
        rows = read(d/'records.json')
        final = read(d/'mid.json')['response']
        final.update(read(d/'verified.json')['response'])
        for i, r in rows.items():
            data = {k: v for k, v in r.items() if k not in ('key', 'force')}
            payload = json.dumps([data, r['force']], ensure_ascii=False, sort_keys=True,
                                 separators=(',', ':')).encode()[1:]
            match = [k for k in keys if hashlib.sha256(
                b'[' + json.dumps(k).encode() + b',' + payload).hexdigest()[:24] == i]
            if not match:
                continue
            if len(match) != 1:
                raise ValueError("Ambiguous intervention input")
            z = final[i]
            info = {x: z.get(x) for x in ('activated', 'instruction', 'category', 'changed',
                                          'observation', 'verifier', 'triggered')}
            info["reviewed"] = bool(z["sup_calls"])
            if z["activated"]:
                notes = [json.loads(c['function']['arguments'])['thought']
                         for m in z['rein_calls'][1] for c in m.get('tool_calls', [])]
                if len(notes) != 1:
                    raise ValueError("ReIn contract")
                info['thought'] = notes[0]
            out[match[0]][i] = info
    return out


def export(root, dest, co):
    idx = read(root/f'phase80/run/{co}.index.json')
    d = root/'phase55'/('extend/run' if co == 'extra' else 'run/'+co)
    source = root/COHORTS[co]
    targets = read(source/('data/reference.json' if co == 'extra' else 'private/targets.json'))
    by_file = defaultdict(list)
    for k, file in idx['loc'].items():
        by_file[file].append(k)
    proofs = read(root/f'phase57/common/{co}/manifest.json')
    cases, hidden = {}, {}
    n = 0
    for file, keys in sorted(by_file.items()):
        src = d/'sealed'/file
        if hashlib.sha256(src.read_bytes()).hexdigest() != proofs['orig'][file]:
            raise ValueError("Baseline archive fingerprint mismatch")
        packed = read(src)
        model = 'qwen' if co == 'extra' else packed['batch']['model']
        records = packed['items' if co == 'extra' else 'records']
        decisions = bridge(d/'controllers'/src.stem, keys)
        for k in keys:
            data = records[k]
            calls, order = {}, {}
            for method, packet in data['choices'].items():
                if method == 'MSCR':
                    continue  # Historical control bundle contains a superseded actor.
                seq = []
                for b in packet.get('all_bills', packet['bills']):
                    token = b['id']
                    seq.append((b['role'], b.get('kind', 'act'), token))
                    if token in calls:
                        continue
                    rel = Path('calls')/model/k/(token+'.json')
                    path = d/rel
                    if not path.exists():
                        path = source/rel
                    call = read(path)
                    req = call['request']
                    if not (call['id'] == token and req['seed'] == b['seed'] and
                            call['usage']['total_tokens'] == b['tokens'] and req['model'] == model):
                        raise ValueError("Model ledger mismatch")
                    sysmsg, msg = [a['content'] for a in req['messages']]
                    calls[token] = dict(seed=b['seed'], tokens=b['tokens'], reply=call['reply'],
                                        prompt=digest([sysmsg, msg, req.get('grammar'), req['max_tokens']]))
                    n += 1
                order[method] = seq
            if len(order) != 8 or not decisions[k]:
                raise ValueError((co, "Incomplete control response set"))
            cases[k] = dict(calls=calls, order=order, model=model, bridge=decisions[k])
            hidden[k] = targets[k] if co == 'extra' else {s:targets[k][s]['args'] for s in 'ab'}
    write(dest/'responses'/f'{co}.json.gz', cases)
    write(dest/'reference'/f'{co}.json.gz', hidden)
    print(co, len(cases), 'windows,', n, 'unique requests', flush=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--archive', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--cohort', choices=COHORTS)
    a = ap.parse_args()
    for folder in ('responses', 'reference'):
        (a.output/folder).mkdir(exist_ok=True, parents=True)
    for co in ([a.cohort] if a.cohort else COHORTS):
        export(a.archive, a.output, co)
