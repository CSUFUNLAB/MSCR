"""Reconstruct the paper experiments offline. Results go into a new directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
STAGES = ('dialogue', 'controls', 'retrieval', 'open', 'fixed', 'parameters', 'teambench', 'gpqa')


def execute(*args):
    subprocess.run([sys.executable, '-B', '-X', 'utf8', *map(str,args)], check=True)


def check_bundle(root):
    manifest = root / 'INPUTS.sha256'
    for line in manifest.read_text(encoding='utf8').splitlines():
        digest, name = line.split('  ',1)
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('Missing input or invalid path: '+name)
        with path.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest() != digest:
                raise ValueError('Wrong version of '+name)
    print('Verified input files.',flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True, help='Extracted private response bundle')
    p.add_argument('--output', type=Path, required=True, help='New results directory')
    p.add_argument('--workers', type=int, default=2)
    p.add_argument('--only', nargs='+', choices=STAGES, default=STAGES)
    p.add_argument('--controllers', type=Path, help='Use pinned author source for dialogue review stages')
    p.add_argument('--official', action='store_true', help='Regrade QA with installed external scorers')
    p.add_argument('--raw', type=Path, help='Rebuild all eight dialogue datasets first')
    p.add_argument('--prepared', type=Path, help='Existing prepared dialogue data instead of --raw')
    a = p.parse_args()
    if not __debug__ or sys.version_info < (3, 12) or a.workers < 1 or (a.raw and a.prepared):
        p.error('Use Python 3.12+, positive workers, no -O, and at most one of --raw and --prepared.')
    if len(set(a.only)) != len(a.only):
        p.error('Duplicate stage')
    if (a.controllers or a.raw or a.prepared) and 'dialogue' not in a.only:
        p.error('Include the dialogue stage')
    root, out = a.input.resolve(), a.output.resolve()
    if root == out or out.is_relative_to(root):
        p.error('Keep results outside the input bundle')
    if (root / 'INPUTS.sha256').is_file():
        check_bundle(root)
    else:
        print('No bundle manifest, verifying each experimental input during execution.',flush=True)
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        p.error('Use an empty output folder')
    if a.raw:
        a.prepared = out / 'prepared'
        execute(ROOT/'tools/prepare_data.py','--raw',a.raw,'--out',a.prepared,'--compare',root/'dialogue')
    runs = {}
    for stage in a.only:
        print('Running',stage,flush=True)
        start = time.monotonic()
        dest = out / stage
        if stage == 'dialogue':
            opts = ['--controllers', a.controllers] if a.controllers else []
            if a.prepared:
                opts += ['--prepared',a.prepared]
            execute(ROOT/'run_experiment.py','replay','--input',root/'dialogue','--output',dest,
                    '--workers',a.workers,'--rebuild-start','--ablations','--subsets',*opts)
            execute(ROOT/'tools/check_run.py',dest)
            execute(ROOT/'tools/paired_from_runs.py','--input',dest,'--output',out/'paired')
        elif stage == 'controls':
            from mscr.experiments.controls import run
            print(run(root/'dialogue',dest))
        elif stage == 'retrieval':
            from mscr.experiments.retrieval import replay
            print(len(replay(root/'retrieval',dest)), 'retrieval groups')
        elif stage == 'open':
            from mscr.experiments.retrieval_open import replay_open
            replay_open(root/'retrieval',dest,official=a.official)
        elif stage == 'fixed':
            from mscr.experiments.retrieval_fixed import replay
            replay(root/'fixed',dest,official=a.official)
        elif stage == 'parameters':
            from mscr.experiments.supplement import run
            print(run(root/'supplement',dest))
        elif stage == 'teambench':
            from mscr.experiments.teambench import replay
            replay(root/'teambench',dest)
        elif stage == 'gpqa':
            dest.mkdir()
            with (dest/'report.txt').open('w', encoding='utf8') as log:
                subprocess.run([sys.executable,'-B','-X','utf8','-m','mscr.experiments.gpqa',
                                '--archive',str(root/'gpqa'),'--check'], cwd=ROOT/'src',
                               stdout=log, check=True)
        runs[stage] = dict(seconds=round(time.monotonic()-start,2), files=len(list(dest.rglob('*'))))
        (out/'completed.json').write_text(json.dumps(runs,indent=2),encoding='utf8')
        print(stage,'complete',runs[stage],flush=True)


if __name__ == '__main__':
    os.environ['PYTHONHASHSEED']='0'
    main()
