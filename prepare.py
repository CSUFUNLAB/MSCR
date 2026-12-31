"""Assemble the paper experiments in a fresh folder."""
import argparse
import io
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parent
REV = "c54e8b7a4b3209b01cff5f24b316d0a53c441ed5"
DEPS = ["src/mscr/candidate_impl", "src/mscr/comparison.py", "src/mscr/experiments",
        "data_splits", "run_suite.py"] + ["tools/"+s+".py" for s in (
        "check_run", "check_suite", "paired_from_runs", "controllers", "fetch_data",
        "prepare_data", "prepare_parameters")]

def main():
  p = argparse.ArgumentParser(description=__doc__)
  p.add_argument("output", type=Path)
  p.add_argument("--repo", type=Path, default=ROOT)
  args = p.parse_args()
  dest = args.output.resolve()
  if dest.exists() or dest.is_relative_to(ROOT):
    p.error("Choose a new folder outside this checkout")
  try:
    data = subprocess.check_output(["git","-C",args.repo,"archive",REV,"--",*DEPS])
  except (OSError, subprocess.CalledProcessError):
    p.error("Supply a full Git clone with --repo")
  dest.mkdir(parents=True)
  with tarfile.open(fileobj=io.BytesIO(data)) as files:
    files.extractall(dest, filter="data")
  for pattern in ("src/**/*.py","run_experiment.py","reproduce.py","pyproject.toml","README.md"):
    for f in ROOT.glob(pattern):
      if f.is_file() and not f.is_symlink():
        out = dest / f.relative_to(ROOT)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, out)
  print(dest)

if __name__ == "__main__":
  main()
