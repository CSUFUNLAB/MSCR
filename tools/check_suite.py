"""Verify the freshly generated study artifacts without reading paper counts."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(paths):
    expected = json.loads((ROOT/'data_splits'/'study_outputs.json').read_bytes())
    for name, digest in expected.items():
        hits = [p / name for p in paths if (p / name).is_file()]
        if len(hits) != 1:
            raise ValueError(f'Expected exactly one result for {name}, got {len(hits)}')
        calculated = hashlib.sha256(hits[0].read_bytes().replace(b'\r\n', b'\n')).hexdigest()
        if calculated != digest:
            raise ValueError(f'{name} differs from the validated replay. Computed {calculated}')
    print('Matched',len(expected),'frozen study outputs.')


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folders', type=Path, nargs='+',help='One suite folder, or disjoint stage output folders')
    check(p.parse_args().folders)
