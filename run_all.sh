#!/bin/bash
# Runs the full pipeline for the active client (set in the app's sidebar) with the real Claude API.
# Usage (from inside the project folder):  bash run_all.sh
# Stops at the first error so later steps never run on stale results.
set -e
cd "$(dirname "$0")"
source .venv/bin/activate
python mapper.py
python checks.py
python match.py
python report.py   # last: grounded in the matching results
python score.py    # only scores sample datasets (they have an answer key)
