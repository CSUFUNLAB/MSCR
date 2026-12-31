"""Assemble the experiment workspace with the pinned benchmark sources."""
import argparse
import io
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parent
REV = 'c54e8b7a4b3209b01cff5f24b316d0a53c441ed5'
DEPS = ['src/mscr/candidate_impl', 'src/mscr/comparison.py', 'src/mscr/experiments',
        'run_suite.py', 'data_splits', 'tools/check_run.py', 'tools/check_suite.py', 'tools/paired_from_runs.py',
        'tools/controllers.py', 'tools/fetch_data.py', 'tools/prepare_data.py', 'tools/prepare_parameters.py']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.add_argument('--repo', type=Path, default=ROOT, help='Full Git clone with benchmark revision')
    args = p.parse_args()
    dest = args.output.resolve()
    if dest.is_relative_to(ROOT) or dest.exists():
        p.error('Choose a new folder outside this checkout')
    try:
        archive = subprocess.check_output(['git', '-C', args.repo, 'archive', REV, '--', *DEPS])
    except (OSError, subprocess.CalledProcessError):
        p.error('Use Git and a full MSCR clone with revision ' + REV)
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(dest, filter='data')
    for pattern in ('src/**/*.py', 'run.ps1', 'run.sh', 'run_experiment.py', 'reproduce.py',
                    'pyproject.toml', 'requirements*.txt', 'README.md'):
        for f in ROOT.glob(pattern):
            if not f.is_file() or f.is_symlink():
                continue
            out = dest / f.relative_to(ROOT)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, out)
    print('Study ready:', dest)


if __name__ == '__main__':
    main()
