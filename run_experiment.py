"""Run from the prepared study folder."""
from pathlib import Path
import sys

if not Path(__file__).resolve().with_name('run_suite.py').is_file():
    sys.exit('Run python prepare.py ../study and cd ../study first')
sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
from mscr.experiments.experiment import main

if __name__ == '__main__':
    main()
