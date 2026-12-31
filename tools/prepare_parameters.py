"""Prepare the seven parameter-submission sources locally without downloading any files."""
import argparse
from collections import Counter
import csv
import gzip
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'src'))
from mscr.experiments.parameter_fresh_sources import SHA256, rebuild, source_url


def prepare(source, output):
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError('Use an empty output directory')
    targets, counts = {}, Counter()
    with gzip.open(output / 'parameters.jsonl.gz', 'xt', encoding='utf8') as tasks:
        for row, target in rebuild(source, REPO / 'data_splits/parameters.csv'):
            key = row['key']
            if key in targets:
                raise ValueError('Duplicate parameter key')
            targets[key] = target
            counts[row['dataset']] += 1
            print(json.dumps(row, ensure_ascii=False, sort_keys=True), file=tasks)
    if len(targets) != 2992:
        raise ValueError('Incomplete position manifest')
    with gzip.open(output / 'parameter_reference.json.gz', 'xt', encoding='utf8') as labels:
        json.dump(targets, labels, ensure_ascii=False, sort_keys=True)
    print(json.dumps(dict(counts), sort_keys=True))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--list', action='store_true', help='Print source paths, URLs and SHA256 checksums')
    cli.add_argument('--source', type=Path, help='Local raw dataset directory')
    cli.add_argument('--output', type=Path, help='Empty private destination')
    args = cli.parse_args()
    if args.list:
        writer = csv.writer(sys.stdout, lineterminator='\n')
        writer.writerow(['path', 'url', 'sha256'])
        for name, check in SHA256.items():
            writer.writerow([name, source_url(name), check])
    elif args.source is None or args.output is None:
        cli.error('Supply --list, or both --source and --output')
    else:
        prepare(args.source, args.output)
