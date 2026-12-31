#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONHASHSEED=0
export PYTHONUTF8=1
test -f run_suite.py || { echo 'Run python3 prepare.py ../study and cd ../study first' >&2; exit 1; }
exec python3 -B run_suite.py "$@"
