#!/bin/bash
# Double-click this file in Finder to launch OMCut.
set -u

cd "$(dirname "$0")" || exit 1

PYTHON_BIN="${OMCUT_PYTHON:-python3}"

# Prefer the project virtualenv when it exists, so a Finder double-click uses
# the same Python that has mlx-lm installed.
if [ -z "${OMCUT_PYTHON:-}" ]; then
  if [ -x ".venv/bin/python" ]; then
    PYTHON_BIN=".venv/bin/python"
  elif [ -x "venv/bin/python" ]; then
    PYTHON_BIN="venv/bin/python"
  fi
fi

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "python3 was not found."
  echo "Install Python 3.12 (Homebrew: brew install python@3.12 python-tk@3.12) and try again."
  read -r -p "Press Enter to close..."
  exit 1
fi

if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
  echo "OMCut requires Python 3.11 or newer."
  echo "This Mac's '$PYTHON_BIN' is too old; current mlx-lm does not support it."
  echo "Install Python 3.12, then recreate the venv:"
  echo "  brew install python@3.12 python-tk@3.12"
  echo "  python3.12 -m venv .venv"
  echo "  source .venv/bin/activate"
  echo "  pip install -r requirements.txt"
  read -r -p "Press Enter to close..."
  exit 1
fi

"$PYTHON_BIN" omcut_resolve.py "$@"
status=$?

if [ "$status" -ne 0 ]; then
  echo
  echo "OMCut exited with status $status."
  read -r -p "Press Enter to close..."
fi

exit "$status"
