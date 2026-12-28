#!/bin/bash
# Builds the Mac app, its disk image Rejectotron-3000.dmg, and appcast.xml, where Sparkle finds the newest version. It uploads
# nothing.
#
#   mac/build.sh             a test build in build/test, with its own data folders. It never looks for updates
#   mac/build.sh --release   the public app in build/release. It needs the public key in mac/update-public-key.txt,
#                            and the files of the app must be committed
#
# Options:
#   --key FILE               sign the update with the private key in this file. Without it, a release uses the Keychain
#   --updates-from ADDRESS   a test build that looks for updates at this address, such as http://localhost:8000. It needs --key,
#                            and the public key in FILE.pub
#   --version NUMBER         a test build with another version than the one in mac/Info.plist
#
# It needs the Command Line Tools, a macOS with "diskutil image create from", and rsvg-convert to draw the icon:
# brew install librsvg
set -euo pipefail

stop() {
  echo "$1" >&2
  exit "${2:-1}"
}

kind=test key= update_address= version=
while [ $# -gt 0 ]; do
  case "$1" in
    --release) kind=release; shift; continue ;;
    --key | --updates-from | --version) [ $# -ge 2 ] || stop "$1 needs a value." 2 ;;
    *) stop "Unknown option: $1" 2 ;;
  esac
  case "$1" in
    # The script changes the folder below, so the path must not depend on it.
    --key) if [[ "$2" = /* ]]; then key=$2; else key=$PWD/$2; fi ;;
    --updates-from) update_address=${2%/} ;;
    --version) version=$2 ;;
  esac
  shift 2
done
cd "$(dirname "$0")/.."

if [ -n "$key" ] && [ ! -f "$key" ]; then stop "There is no key in $key."; fi
if [ $kind = release ]; then
  identifier=io.github.sajgal.rejectotron3000 flags=
  [ -z "$update_address" ] || stop "A release always uses the public update address, so --updates-from is only for test builds." 2
  [ -z "$version" ] || stop "The version of a release is in mac/Info.plist, so --version is only for test builds." 2
  # The app also gets the disk image from here. Every release has the same two file names.
  update_address=https://github.com/sajgal/rejectotron-3000/releases/latest/download
  public_key_file=mac/update-public-key.txt
else
  identifier=local.rejectotron.dev flags="-D TEST_BUILD"
  if [ -n "$update_address" ]; then
    [[ "$update_address" =~ ^http://localhost:[0-9]+$ ]] || stop "A test build looks for updates only on this Mac, at an address such as http://localhost:8000." 2
    [ -n "$key" ] || stop "--updates-from needs --key, because the app installs only signed updates." 2
    public_key_file=$key.pub
  elif [ -n "$key" ]; then
    stop "In a test build, --key needs --updates-from." 2
  fi
fi
if [ -n "$update_address" ]; then
  public_key=$(tr -d '[:space:]' 2>/dev/null <"$public_key_file" || true)
  # 32 bytes as base64.
  [[ "$public_key" =~ ^[A-Za-z0-9+/]{43}=$ ]] || stop "There is no public key in $public_key_file. The app needs it to check updates. \"Updates\" in README.md says how to make one."
fi

if [ $kind = release ]; then
  # The app names the commit it was built from, so everybody can find its code.
  commit=$(git rev-parse --verify --quiet HEAD) || stop "Nothing was built. The code is not in a git repository with a commit, and a release names its commit."
  changes=$(git status --porcelain --untracked-files=all -- mac select_tool.py resolve_ops.py index.html LICENSE)
  [ -z "$changes" ] || stop "Nothing was built. These files of the app are not committed:
$changes"
fi

if ! command -v rsvg-convert >/dev/null; then
  stop "rsvg-convert is missing. The build draws the icon with it. To install it: brew install librsvg"
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mac/get-sparkle.sh "$work/sparkle"

# Sparkle's tool prints the content of a key file that it cannot read, so its output must not appear.
sign() {
  if [ -n "$key" ]; then
    "$work/sparkle/bin/sign_update" --ed-key-file "$key" "$@" 2>/dev/null || return 1
  else
    "$work/sparkle/bin/sign_update" --account rejectotron-3000 "$@"
  fi
}
# A small file shows whether the private key is the right one, before the last build is deleted.
if [ -n "$update_address" ]; then
  echo "This file tests the key." >"$work/key-test"
  signature=$(sign -p "$work/key-test") || stop "Nothing was built. Sparkle could not use the private key in ${key:-the Keychain}."
  swift mac/update-key.swift check "$public_key" "$signature" "$work/key-test" ||
    stop "Nothing was built. The private key in ${key:-the Keychain} does not belong to the public key in $public_key_file, so the app would refuse the update."
fi

app="build/$kind/Rejectotron 3000.app"
contents="$app/Contents"
image="build/$kind/Rejectotron-3000.dmg"
appcast="build/$kind/appcast.xml"
rm -rf "$app" "$image" "$appcast"
mkdir -p "$contents/MacOS" "$contents/Helpers" "$contents/Frameworks" "$contents/Resources/app" "$contents/Resources/Licences"

cp mac/Info.plist "$contents/Info.plist"
plutil -replace CFBundleIdentifier -string "$identifier" "$contents/Info.plist"
if [ -n "$version" ]; then
  plutil -replace CFBundleShortVersionString -string "$version" "$contents/Info.plist"
  plutil -replace CFBundleVersion -string "$version" "$contents/Info.plist"
fi
if [ -n "$update_address" ]; then
  plutil -insert SUFeedURL -string "$update_address/appcast.xml" "$contents/Info.plist"
  plutil -insert SUPublicEDKey -string "$public_key" "$contents/Info.plist"
fi
if [ $kind = release ]; then plutil -insert SourceCommit -string "$commit" "$contents/Info.plist"; fi
cp mac/__main__.py select_tool.py resolve_ops.py index.html "$contents/Resources/app/"
# ditto keeps the links in the framework, and with them its signature.
ditto "$work/sparkle/Sparkle.framework" "$contents/Frameworks/Sparkle.framework"
cp LICENSE "$contents/Resources/Licences/Rejectotron 3000.txt"
cp "$work/sparkle/LICENSE" "$contents/Resources/Licences/Sparkle.txt"
swiftc -O -swift-version 6 -target arm64-apple-macos15.0 $flags -F "$contents/Frameworks" -framework Sparkle \
  -Xlinker -rpath -Xlinker @executable_path/../Frameworks mac/app/*.swift -o "$contents/MacOS/Rejectotron 3000"
swiftc -O -swift-version 6 -target arm64-apple-macos15.0 mac/preview/main.swift -o "$contents/Helpers/make-preview"

# At 16 pixels the X and the check mark of the icon are not readable, so that size has its own drawing.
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
# Sparkle keeps the signature that it comes with. The entitlement lets the app load it. The app is signed last.
codesign --force --sign - --options runtime --entitlements mac/entitlements.plist "$app"
codesign --verify --strict --deep "$app"
echo "Built $app"

mkdir "$work/image"
ditto "$app" "$work/image/Rejectotron 3000.app"
ln -s /Applications "$work/image/Applications"
# Not hdiutil create. While other builds run, it often leaves the new image attached, without a volume and without an error.
# It writes its progress and the reason of a failure to the same place, so both appear only after a failure.
diskutil image create from --format UDZO --volumeName "Rejectotron 3000" "$work/image" "$image" >"$work/image.log" 2>&1 ||
  stop "The disk image could not be made. $(cat "$work/image.log")"
echo "Built $image"

if [ -z "$update_address" ]; then exit; fi

not_signed="The update was not signed, so there is no appcast.xml."
signature=$(sign -p "$image") || stop "$not_signed Sparkle could not use the private key in ${key:-the Keychain}."

value() { plutil -extract "$1" raw "$contents/Info.plist"; }
cat >"$work/appcast.xml" <<END
<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
  <channel>
    <title>Rejectotron 3000</title>
    <sparkle:bundleIdentifier>$identifier</sparkle:bundleIdentifier>
    <item>
      <title>$(value CFBundleShortVersionString)</title>
      <pubDate>$(LC_ALL=C date -u "+%a, %d %b %Y %H:%M:%S +0000")</pubDate>
      <sparkle:version>$(value CFBundleVersion)</sparkle:version>
      <sparkle:shortVersionString>$(value CFBundleShortVersionString)</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>$(value LSMinimumSystemVersion)</sparkle:minimumSystemVersion>
      <sparkle:hardwareRequirements>arm64</sparkle:hardwareRequirements>
      <enclosure url="$update_address/$(basename "$image")" type="application/octet-stream" length="$(stat -f %z "$image")" sparkle:edSignature="$signature"/>
    </item>
  </channel>
</rss>
END
sign "$work/appcast.xml" >/dev/null || stop "$not_signed"
cp "$work/appcast.xml" "$appcast"
echo "Built $appcast"
