"""Build two-query inputs and separate reference records without any model calls."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from mscr.experiments.datasets import NAMES, compare, prepare
from mscr.experiments.datasets.pins import SHA256
from mscr.experiments.datasets.sources import source_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, help='Directory with local, unmodified published data')
    parser.add_argument('--out', type=Path, help='Empty private output folder outside this repository')
    parser.add_argument('--dataset', choices=NAMES, action='append', help='Repeat to select more datasets')
    parser.add_argument('--limit', type=int, help='Take the first N positions per dataset for a smoke test')
    parser.add_argument('--list-files', action='store_true', help='Print the input file list and SHA-256')
    parser.add_argument('--list-urls', action='store_true', help='Print source URLs and expected local names')
    parser.add_argument('--compare', type=Path, help='Check the complete build against a private dialogue export')
    args = parser.parse_args()
    if args.list_files or args.list_urls:
        for name, digest in SHA256.items():
            if not args.dataset or name.split('/')[0] in {d.split()[0] for d in args.dataset}:
                print(source_url(name) if args.list_urls else digest, name)
        return
    if not args.out or not (args.raw or args.compare):
        parser.error('Supply --out with --raw for a build or --compare for verification')
    if args.compare and (args.dataset or args.limit):
        parser.error('Comparison requires the complete split')
    if args.raw:
        summary = prepare(args.raw, args.out, datasets=args.dataset, limit=args.limit)
        print(json.dumps({k: summary[k] for k in ('windows', 'datasets', 'cohorts')}, indent=2))
    if args.compare:
        print(json.dumps(compare(args.out, args.compare), indent=2))


if __name__ == '__main__':
    main()
