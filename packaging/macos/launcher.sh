#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/../Resources" && pwd)"
LOG_DIR="$HOME/Library/Logs/OMCut"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/omcut-launch.log"

notify() {
  /usr/bin/osascript -e "display dialog \"$1\" with title \"OMCut\" buttons {\"OK\"} default button \"OK\" with icon caution" >/dev/null 2>&1 || true
}

# Find python (prefer user-installed 3.11+; system python may lack tkinter/mlx)
PY=""
for c in /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  notify "Python 3.11+ not found. Install Python (python.org/Homebrew) then open OMCut again."
  exit 1
fi

# Bootstrap venv on first launch
VENV="$HOME/.omcut/venv"
if [ ! -x "$VENV/bin/python" ]; then
  mkdir -p "$HOME/.omcut"
  "$PY" -m venv "$VENV" >>"$LOG" 2>&1 || { notify "Failed to create Python environment. See $LOG"; exit 1; }
  "$VENV/bin/python" -m pip install --upgrade pip >>"$LOG" 2>&1 || true
  "$VENV/bin/python" -m pip install mlx-lm >>"$LOG" 2>&1 || { notify "Failed to install MLX dependency. See $LOG"; exit 1; }
fi

export PYTHONPATH="$APP_DIR${PYTHONPATH:+:$PYTHONPATH}"
cd "$APP_DIR"
exec "$VENV/bin/python" "$APP_DIR/omcut_resolve.py" gui >>"$LOG" 2>&1
