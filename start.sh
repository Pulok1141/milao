#!/bin/sh
# Starts the Milao demo on macOS or Linux. Needs uv, or Python 3.11 or newer.
set -e
cd "$(dirname "$0")/backend"
if [ ! -x .venv/bin/milao ]; then
  echo "Setting up. This happens once and takes a minute or two."
  if command -v uv >/dev/null; then
    uv sync --locked
  else
    python3 -m venv .venv
    .venv/bin/pip install --quiet -e .
  fi
fi
exec .venv/bin/milao serve --demo --open
