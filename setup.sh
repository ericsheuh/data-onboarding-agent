#!/bin/bash
# One-time setup. Usage (from inside the project folder):  bash setup.sh
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
source .venv/bin/activate
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt
[ -f .env ] || cp .env.example .env
echo ""
echo "Setup done. Next: open the .env file in this folder and paste your API key after ANTHROPIC_API_KEY="
