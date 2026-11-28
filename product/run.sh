#!/bin/sh
# Start the Sponsorship Command Center on http://localhost:8000 (needs Python 3.10 or newer)
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  PY=""
  for c in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then PY="$c"; break; fi
  done
  [ -z "$PY" ] && { echo "Python 3.10+ is required (https://www.python.org/downloads/)"; exit 1; }
  "$PY" -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/python -m uvicorn app.main:app --port "${PORT:-8000}" --host "${HOST:-127.0.0.1}"
