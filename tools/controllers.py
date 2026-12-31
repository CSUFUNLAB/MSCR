"""Fetch only the pinned public upstream files, or validate existing local files."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mscr.experiments.pins import CONTROLLERS
from mscr.experiments.upstream import Controllers


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path, help='External controller source folder')
    p.add_argument('--fetch', action='store_true', help='Download missing files from pinned GitHub revisions')
    args = p.parse_args()
    for project, spec in CONTROLLERS.items():
        print(project, spec['repository'], spec['rev'])
        if args.fetch:
            for rel, digest in spec['files'].items():
                dest = args.root / project / rel
                if dest.exists():
                    continue
                project_path = spec['repository'].removeprefix('https://github.com/')
                url = f"https://raw.githubusercontent.com/{project_path}/{spec['rev']}/{rel}"
                with urlopen(url, timeout=60) as response:
                    raw = response.read()
                if sha256(raw.replace(b'\r\n', b'\n')).hexdigest() != digest:
                    raise ValueError(f"Unexpected content for {rel}")
                dest.parent.mkdir(parents=True,exist_ok=True)
                with dest.open('xb') as f:
                    f.write(raw)
    with Controllers(args.root):
        print('Source hashes and worker startup verified.')


if __name__ == '__main__':
    main()
