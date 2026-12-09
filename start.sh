#!/usr/bin/env bash
# One-command launcher: creates the venv on first run, then starts the app.
cd "$(dirname "$0")"
[ -d .venv ] || { python3.13 -m venv .venv 2>/dev/null || python3 -m venv .venv; }
.venv/bin/pip install -q -r requirements.txt
exec .venv/bin/python server.py   # legacy Gradio UI: .venv/bin/python run.py
