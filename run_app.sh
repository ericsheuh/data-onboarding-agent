#!/bin/bash
# Opens the app in your browser. Usage (from inside the project folder):  bash run_app.sh
# Press Ctrl + C in this window to stop the app.
cd "$(dirname "$0")"
source .venv/bin/activate
pip install --quiet -r requirements.txt   # picks up Streamlit the first time
( sleep 4; open http://localhost:8501 ) &  # open the browser once the app has started
streamlit run app.py
