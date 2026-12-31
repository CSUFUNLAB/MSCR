"""Check or retrieve the source artifacts used for one of the two dialogue panels."""
import argparse
import hashlib
import os
from pathlib import Path
import sys
import tempfile
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from mscr.experiments.datasets.pins import SHA256
from mscr.experiments.datasets.sources import source_url
from mscr.experiments import parameter_fresh_sources as param


def verify(path, digest):
    with path.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
            raise ValueError(f'Wrong SHA-256 for {path.name}. Check the recorded revision.')


def acquire(root, name, expected, fetch, url):
    path = (root/name).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Source path escaped root')
    if not path.exists() and fetch:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            tmp = Path(folder)/'download'
            with urlopen(url, timeout=120) as response, tmp.open('xb') as dest:
                while chunk := response.read(1024 * 1024):
                    dest.write(chunk)
            verify(tmp, expected)
            if path.exists():
                raise FileExistsError(path)
            os.replace(tmp, path)
    verify(path,expected)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root',type=Path,help='Local data directory outside the checkout')
    cli.add_argument('--fetch',action='store_true',help='Download missing files after checking source access terms')
    cli.add_argument('--source',help='Source directory name, e.g. CamRest676 or SGD')
    cli.add_argument('--parameters',action='store_true',help='Select the parameter panel (126 files)')
    args=cli.parse_args()
    root=args.root.resolve()
    errors=0
    files, link = (param.SHA256, param.source_url) if args.parameters else (SHA256,source_url)
    if args.source and args.source not in {k.split("/")[0] for k in files}:
        cli.error('Unknown source for selected panel')
    if root.is_relative_to(Path(__file__).resolve().parents[1]):
        cli.error('Keep private source files outside the checkout')
    for name, expected in files.items():
        if args.source and not name.startswith(args.source+'/'):
            continue
        try:
            acquire(root,name,expected,args.fetch,link(name))
            print('Verified',name,flush=True)
        except (OSError,ValueError) as error:
            print(name, error, link(name),file=sys.stderr)
            errors+=1
    if errors:
        raise SystemExit(f'{errors} unavailable or mismatched files. Supply authorized copies at the listed paths.')


if __name__=='__main__':
    main()
