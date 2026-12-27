#!/bin/bash
# Builds the Mac app with only the Command Line Tools.
#
#   mac/build.sh             a test build in build/test, with its own data folders
#   mac/build.sh --release   the public app in build/release
set -euo pipefail
cd "$(dirname "$0")/.."

case "${1:-}" in
  "") kind=test identifier=local.rejectotron.dev ;;
  --release) kind=release identifier=io.github.sajgal.rejectotron3000 ;;
  *) echo "Unknown option: $1" >&2; exit 2 ;;
esac

app="build/$kind/Rejectotron 3000.app"
contents="$app/Contents"
rm -rf "$app"
mkdir -p "$contents/MacOS" "$contents/Resources/app"

cp mac/Info.plist "$contents/Info.plist"
plutil -replace CFBundleIdentifier -string "$identifier" "$contents/Info.plist"
cp mac/__main__.py select_tool.py resolve_ops.py index.html "$contents/Resources/app/"
swiftc -O -swift-version 6 -target arm64-apple-macos15.0 mac/app/*.swift -o "$contents/MacOS/Rejectotron 3000"

# The entitlement lets the app load Sparkle, which has another signature.
codesign --force --sign - --options runtime --entitlements mac/entitlements.plist "$app"
codesign --verify --strict "$app"
echo "Built $app"
