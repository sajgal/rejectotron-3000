#!/bin/bash
# Builds the Mac app and its disk image, Rejectotron-3000.dmg. It uploads nothing.
#
#   mac/build.sh             a test build in build/test, with its own data folders
#   mac/build.sh --release   the public app in build/release
#
# It needs the Command Line Tools, and rsvg-convert to draw the icon: brew install librsvg
set -euo pipefail
cd "$(dirname "$0")/.."

case "${1:-}" in
  "") kind=test identifier=local.rejectotron.dev flags="-D TEST_BUILD" ;;
  --release) kind=release identifier=io.github.sajgal.rejectotron3000 flags= ;;
  *) echo "Unknown option: $1" >&2; exit 2 ;;
esac

if ! command -v rsvg-convert >/dev/null; then
  echo "rsvg-convert is missing. The build draws the icon with it. To install it: brew install librsvg" >&2
  exit 1
fi

app="build/$kind/Rejectotron 3000.app"
contents="$app/Contents"
image="build/$kind/Rejectotron-3000.dmg"
rm -rf "$app" "$image"
mkdir -p "$contents/MacOS" "$contents/Helpers" "$contents/Resources/app"

cp mac/Info.plist "$contents/Info.plist"
plutil -replace CFBundleIdentifier -string "$identifier" "$contents/Info.plist"
cp mac/__main__.py select_tool.py resolve_ops.py index.html "$contents/Resources/app/"
swiftc -O -swift-version 6 -target arm64-apple-macos15.0 $flags mac/app/*.swift -o "$contents/MacOS/Rejectotron 3000"
swiftc -O -swift-version 6 -target arm64-apple-macos15.0 mac/preview/main.swift -o "$contents/Helpers/make-preview"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# At 16 pixels the X of the icon is not readable, so that size has its own drawing.
mkdir "$work/icon.iconset"
for size in 16 32 128 256 512; do
  for scale in 1 2; do
    pixels=$((size * scale)) drawing=mac/icon.svg name="icon_${size}x$size"
    if [ $pixels = 16 ]; then drawing=mac/icon-16.svg; fi
    if [ $scale = 2 ]; then name="$name@2x"; fi
    rsvg-convert --width $pixels --height $pixels "$drawing" --output "$work/icon.iconset/$name.png"
  done
done
iconutil --convert icns "$work/icon.iconset" --output "$contents/Resources/icon.icns"

# The preview program comes first, because the app's signature covers it. It needs no entitlement.
codesign --force --sign - --options runtime --identifier "$identifier.make-preview" "$contents/Helpers/make-preview"
# The entitlement lets the app load Sparkle, which has another signature.
codesign --force --sign - --options runtime --entitlements mac/entitlements.plist "$app"
codesign --verify --strict --deep "$app"
echo "Built $app"

mkdir "$work/image"
ditto "$app" "$work/image/Rejectotron 3000.app"
ln -s /Applications "$work/image/Applications"
# Not -quiet, because that hides the reason of a failure too.
hdiutil create -volname "Rejectotron 3000" -srcfolder "$work/image" -format UDZO "$image" >/dev/null
echo "Built $image"
