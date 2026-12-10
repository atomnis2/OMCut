#!/bin/bash
# Double-click this file once to create .venv and install OMCut's dependencies.
set -u

cd "$(dirname "$0")" || exit 1

PYTHON_BIN=""

for candidate in python3.15 python3.14 python3.13 python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
      PYTHON_BIN="$candidate"
      break
    fi
  fi
done

if [ -z "$PYTHON_BIN" ]; then
  echo "OMCut requires Python 3.11 or newer."
  echo
  echo "Install Python 3.12 with:"
  echo "  brew install python@3.12 python-tk@3.12"
  echo
  echo "Then double-click Install_OMCut.command again."
  read -r -p "Press Enter to close..."
  exit 1
fi

PY_VERSION="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
echo "Using $PYTHON_BIN (Python $PY_VERSION)."

if ! "$PYTHON_BIN" -c 'import tkinter' >/dev/null 2>&1; then
  echo
  echo "tkinter is missing for Python $PY_VERSION."
  echo "Install it with:"
  echo "  brew install python-tk@$PY_VERSION"
  echo
  echo "Then double-click Install_OMCut.command again."
  read -r -p "Press Enter to close..."
  exit 1
fi

echo "Creating .venv..."
if ! "$PYTHON_BIN" -m venv .venv; then
  echo "Could not create the virtual environment."
  read -r -p "Press Enter to close..."
  exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate

echo "Installing dependencies (this can take a few minutes)..."
python -m pip install --upgrade pip
if ! python -m pip install -r requirements.txt; then
  echo
  echo "Dependency installation failed. Check the error above."
  read -r -p "Press Enter to close..."
  exit 1
fi
if ! python -m pip install -e .; then
  echo
  echo "Could not install the omcut command. Check the error above."
  read -r -p "Press Enter to close..."
  exit 1
fi

echo
echo "Done. Double-click Launch_OMCut.command to start OMCut."
read -r -p "Press Enter to close..."
