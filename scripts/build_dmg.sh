#!/usr/bin/env bash
set -euo pipefail

# Build a macOS DMG for OMCut with a clickable .app (GUI launch).
# Always produce a .dmg for releases.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="${1:-0.1.0}"
NAME="OMCut-${VERSION}-macOS-AppleSilicon"
STAGE="$(mktemp -d /tmp/omcut-dmg.XXXXXX)"
APP="$STAGE/OMCut.app"
OUT="$ROOT/dist/${NAME}.dmg"
ID="com.originalmotion.omcut"

mkdir -p "$ROOT/dist" "$APP/Contents/MacOS" "$APP/Contents/Resources"

# App bundle
cp "$ROOT/packaging/macos/Info.plist" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$APP/Contents/Info.plist" >/dev/null 2>&1 || true
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$APP/Contents/Info.plist" >/dev/null 2>&1 || true
cp "$ROOT/packaging/macos/OMCut.icns" "$APP/Contents/Resources/OMCut.icns"
cp "$ROOT/packaging/macos/launcher.sh" "$APP/Contents/MacOS/OMCut"
chmod +x "$APP/Contents/MacOS/OMCut"

# Bundle source/resources the launcher runs
rsync -a \
  --exclude='.git' --exclude='.env.local' --exclude='.env' \
  --exclude='__pycache__' --exclude='.DS_Store' --exclude='.venv' \
  --exclude='venv' --exclude='.pytest_cache' --exclude='.ruff_cache' \
  --exclude='*.pyc' --exclude='.coverage' --exclude='htmlcov' \
  --exclude='dist' --exclude='build' --exclude='*.egg-info' \
  "$ROOT/" "$APP/Contents/Resources/"

# Basic bundle metadata
printf 'APPL????' > "$APP/Contents/PkgInfo"

# Ad-hoc sign (no Apple Developer cert in this environment) for bundle identity
codesign --force --deep --sign - --identifier "$ID" "$APP" 2>/dev/null || true

ln -s /Applications "$STAGE/Applications" || true
rm -f "$OUT"
hdiutil create -volname "OMCut" -srcfolder "$STAGE" -ov -format UDZO "$OUT" >/dev/null
echo "Built: $OUT"
