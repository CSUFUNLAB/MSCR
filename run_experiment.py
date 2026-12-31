from pathlib import Path
import sys

if __name__ == "__main__":
  root = Path(__file__).resolve().parent
  if not (root / "run_suite.py").is_file():
    sys.exit("Run prepare.py and cd to the study folder first")
  sys.path.insert(0, str(root / "src"))
  from mscr.experiments.experiment import main
  main()
