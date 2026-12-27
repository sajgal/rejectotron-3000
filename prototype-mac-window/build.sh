#!/bin/bash
# PROTOTYPE, throwaway. Builds the app from the current code and opens it. Pass --no-open to only build.
set -e
cd "$(dirname "$0")"
APP="Rejectotron 3000 prototype.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/app"
cp __main__.py ../select_tool.py ../resolve_ops.py ../index.html "$APP/Contents/Resources/app/"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.rejectotron.prototype</string>
<key>CFBundleName</key><string>Rejectotron 3000 prototype</string>
<key>CFBundleExecutable</key><string>Rejectotron</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSMinimumSystemVersion</key><string>15.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
<key>NSRemovableVolumesUsageDescription</key><string>To show previews of footage on this drive.</string>
<key>NSNetworkVolumesUsageDescription</key><string>To show previews of footage on this drive.</string>
<key>NSDesktopFolderUsageDescription</key><string>To show previews of footage on your Desktop.</string>
<key>NSDocumentsFolderUsageDescription</key><string>To show previews of footage in your Documents.</string>
</dict></plist>
PLIST
swiftc -O -swift-version 5 -target arm64-apple-macos15.0 main.swift selftest.swift -o "$APP/Contents/MacOS/Rejectotron"
codesign --force --sign - --options runtime "$APP"
codesign --verify --strict "$APP" && echo "Built $APP"
[ "$1" = "--no-open" ] || open "$APP"
