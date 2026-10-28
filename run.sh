#!/bin/bash
# Start the read-only DB explorer at http://127.0.0.1:8765, then log in on the page.
cd "$(dirname "$0")"
[ -d venv ] || { python3 -m venv venv && ./venv/bin/pip install -q -r requirements.txt; }
exec ./venv/bin/python -u app.py
