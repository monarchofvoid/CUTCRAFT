#!/usr/bin/env bash
# CUTCRAFT on Linux/macOS/WSL
set -e
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[asr,scenes]"; }
. .venv/bin/activate
python -m cutcraft doctor
python -m cutcraft serve "$@"
