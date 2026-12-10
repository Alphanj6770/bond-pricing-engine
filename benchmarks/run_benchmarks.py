"""Thin wrapper: `python benchmarks/run_benchmarks.py [--workloads W1,W2,W3] [--out results]`.

All logic lives in `bondforge.bench`; this file exists so the benchmark has a conventional entry point.
"""

import sys

from bondforge.cli import main

if __name__ == "__main__":
    sys.exit(main(["benchmark", *sys.argv[1:]]))
