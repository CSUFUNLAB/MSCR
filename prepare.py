"""Assemble the paper experiments in a fresh folder."""
import argparse
import io
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent
URL = "https://github.com/CSUFUNLAB/MSCR.git"
REV = "c54e8b7a4b3209b01cff5f24b316d0a53c441ed5"
DEPS = ["src/mscr/candidate_impl", "src/mscr/comparison.py", "src/mscr/experiments",
        "data_splits", "run_suite.py"] + ["tools/"+s+".py" for s in (
        "check_run", "check_suite", "paired_from_runs", "controllers", "fetch_data",
        "prepare_data", "prepare_parameters")]

def archive(repo):
  return subprocess.check_output(["git","-C",repo,"archive",REV,"--",*DEPS])

def fetch_archive():
  # Keep the user's checkout and Git configuration untouched.
  with tempfile.TemporaryDirectory(prefix="mscr-") as tmp:
    subprocess.run(["git","init","--bare","-q",tmp],check=True)
    subprocess.run(["git","-C",tmp,"fetch","-q","--no-tags","--depth=1",URL,REV],check=True)
    return archive(tmp)

def main():
  p = argparse.ArgumentParser(description=__doc__)
  p.add_argument("output", type=Path)
  source = p.add_mutually_exclusive_group()
  source.add_argument("--repo", type=Path, default=ROOT, help="Local clone containing the pinned commit")
  source.add_argument("--fetch", action="store_true", help="Download the pinned source commit from GitHub")
  args = p.parse_args()
  dest = args.output.resolve()
  if dest.exists() or dest.is_relative_to(ROOT):
    p.error("Choose a new folder outside this checkout")
  try:
    data = fetch_archive() if args.fetch else archive(args.repo)
  except FileNotFoundError:
    p.error("Install Git and make sure it is on PATH")
  except subprocess.CalledProcessError:
    if args.fetch:
      p.error(f"Could not fetch or archive {REV} from {URL}. Try --repo PATH_TO_FULL_CLONE offline.")
    p.error(f"Cannot read {REV}. Use --repo PATH_TO_FULL_CLONE offline or --fetch with network access.")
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
