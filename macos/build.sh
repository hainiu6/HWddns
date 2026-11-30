#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
version="$(sed -n 's/^VERSION=//p' macos/install.sh)"
python_exec="${PYTHON:-python3}"
"$python_exec" -m PyInstaller --noconfirm --clean --onedir --windowed \
  --name HWddns --target-architecture arm64 --osx-bundle-identifier io.github.hainiu6.hwddns \
  --collect-all tzdata --hidden-import six --hidden-import six.moves.urllib.parse \
  --add-data templates:templates --add-data static:static macos_launcher.py

app="dist/HWddns.app"
plutil -replace CFBundleShortVersionString -string "$version" "$app/Contents/Info.plist"
plutil -replace CFBundleVersion -string "$version" "$app/Contents/Info.plist"
plutil -replace LSMinimumSystemVersion -string "13.0" "$app/Contents/Info.plist"
plutil -replace LSUIElement -bool YES "$app/Contents/Info.plist"
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
"$app/Contents/MacOS/HWddns" --self-test
ditto -c -k --keepParent "$app" dist/HWddns-macOS-arm64.zip
