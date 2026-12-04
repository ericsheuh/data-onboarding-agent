#!/bin/bash
# Runs the full pipeline end to end with the real Claude API.
# Usage (from inside the project folder):  bash run_all.sh
# Stops at the first error so later steps never run on stale results.
set -e
cd "$(dirname "$0")"
source .venv/bin/activate
python generate_data.py
python mapper.py
python score_mapping.py
python checks.py
python score_quality.py
python match.py
python score_matching.py
python report.py   # last: grounded in the matching results
