"""Run from an unpacked source tree, without installing anything."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
from mscr.experiments.experiment import main

if __name__ == '__main__':
    main()
