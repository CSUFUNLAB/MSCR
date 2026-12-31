"""Compare freshly produced per-window CSVs with submission fingerprints."""
import argparse
import hashlib
import json
from pathlib import Path


def check(folder):
    manifest = Path(__file__).resolve().parents[1] / 'data_splits' / 'study_outputs.json'
    expected = json.loads(manifest.read_bytes())
    for name, value in expected.items():
        if not name.startswith('dialogue/'):
            continue
        filename = Path(name).name
        digest = hashlib.sha256((folder / filename).read_bytes().replace(b'\r\n', b'\n')).hexdigest()
        if digest != value:
            raise ValueError(f"Unexpected dialogue output: {filename}")
        print(filename, "matched")
    return True


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    check(parser.parse_args().folder)
