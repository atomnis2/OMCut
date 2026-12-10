#!/usr/bin/env bash
set -euo pipefail

# Build a self-contained macOS DMG for OMCut (Apple Silicon alpha).
# Requires: Python 3.11+ build env with pyinstaller + project deps installed.
# Optional: ffmpeg binary bundled via OMCUT_FFMPEG_BIN or discovered on PATH.
# Optional: DeepFilterNet bundled if installed in the build environment.
#
# Usage:
#   ./scripts/build_dmg.sh [version]
#   OMCUT_PYTHON=/path/to/python ./scripts/build_dmg.sh 0.2.0

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="${1:-0.2.0}"
NAME="OMCut-${VERSION}-macOS-AppleSilicon-selfcontained"
DIST="$ROOT/dist"
BUILD="$ROOT/build/pyinstaller"
STAGE="$(mktemp -d /tmp/omcut-dmg.XXXXXX)"
OUT="$DIST/${NAME}.dmg"
PYTHON_BIN="${OMCUT_PYTHON:-}"

if [[ -z "$PYTHON_BIN" ]]; then
  for c in "$ROOT/.venv/bin/python" "/tmp/omcut-py312build/bin/python" "python3.12" "python3"; do
    if command -v "$c" >/dev/null 2>&1; then PYTHON_BIN="$c"; break; fi
    if [[ -x "$c" ]]; then PYTHON_BIN="$c"; break; fi
  done
fi

if [[ -z "$PYTHON_BIN" ]]; then
  echo "error: Python not found. Set OMCUT_PYTHON or create .venv" >&2
  exit 1
fi

if ! "$PYTHON_BIN" -m PyInstaller --version >/dev/null 2>&1; then
  echo "error: PyInstaller not installed in $PYTHON_BIN" >&2
  echo "  $PYTHON_BIN -m pip install pyinstaller" >&2
  exit 1
fi

mkdir -p "$DIST" "$BUILD"

echo "==> Building OMCut.app (self-contained) with $PYTHON_BIN"
# Build app
PYI_ARGS=(
  --noconfirm --clean --windowed
  --name OMCut
  --distpath "$DIST"
  --workpath "$BUILD/work"
  --specpath "$BUILD"
  --collect-all mlx
  --collect-all mlx_lm
)

# Optional icon
if [[ -f "$ROOT/packaging/macos/OMCut.icns" ]]; then
  PYI_ARGS+=(--icon "$ROOT/packaging/macos/OMCut.icns")
fi

# Optional ffmpeg bundling
FFMPEG_BIN="${OMCUT_FFMPEG_BIN:-$(command -v ffmpeg || true)}"
if [[ -n "$FFMPEG_BIN" && -f "$FFMPEG_BIN" ]]; then
  echo "==> Bundling ffmpeg: $FFMPEG_BIN"
  PYI_ARGS+=(--add-binary "$FFMPEG_BIN:.")
else
  echo "==> ffmpeg not found (bundle will rely on system ffmpeg). Set OMCUT_FFMPEG_BIN to bundle."
fi

# Optional DeepFilterNet bundling (only if installed in build env)
if "$PYTHON_BIN" -c "import df" >/dev/null 2>&1; then
  echo "==> Bundling DeepFilterNet (df) from build environment"
  PYI_ARGS+=(--collect-all df)
  if "$PYTHON_BIN" -c "import deepfilternet" >/dev/null 2>&1; then
    PYI_ARGS+=(--collect-all deepfilternet)
  fi
else
  echo "==> DeepFilterNet not installed in build env (skipping bundle; FFmpeg-only cleanup still works)"
fi

"$PYTHON_BIN" -m PyInstaller "${PYI_ARGS[@]}" "$ROOT/omcut_resolve.py"

APP="$DIST/OMCut.app"
if [[ ! -d "$APP" ]]; then
  echo "error: build failed, $APP not found" >&2
  exit 1
fi

# Copy docs/resources into app Resources for reference
RES="$APP/Contents/Resources"
mkdir -p "$RES/docs"
cp -f "$ROOT/README.md" "$ROOT/CHANGELOG.md" "$ROOT/LICENSE" "$RES/" 2>/dev/null || true
cp -R "$ROOT/docs/assets" "$RES/docs/" 2>/dev/null || true

# Update plist version
PLIST="$APP/Contents/Info.plist"
if [[ -f "$PLIST" ]]; then
  /usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST" >/dev/null 2>&1 || true
  /usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$PLIST" >/dev/null 2>&1 || true
fi

# Ad-hoc sign bundle (not notarized)
codesign --force --deep --sign - "$APP" 2>/dev/null || true

# Stage DMG
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "$OUT"
hdiutil create -volname "OMCut" -srcfolder "$STAGE" -ov -format UDZO "$OUT" >/dev/null
echo "Built: $OUT"
echo "NOTE: Unsigned/not notarized. On first open: right-click > Open or allow in Privacy & Security."
