#!/bin/bash
# Unpacks Sparkle, which updates the app, into a new folder: the framework, its licence texts, and the tools for the signing key.
#
#   mac/get-sparkle.sh FOLDER
#
# It downloads Sparkle once, from its official GitHub release, and keeps the archive in build/sparkle. The repository does not
# hold it, because 16 MB would stay in the history with each new version. The checksum comes from that release, and nothing
# is unpacked before it matches.
set -euo pipefail
version=2.11.1
checksum=d1ab0b72bb04127d1bc3c530a65521a69399149c772d18937e4b5a18a73ade98
address="https://github.com/sparkle-project/Sparkle/releases/download/$version/Sparkle-$version.tar.xz"

folder=${1:?"Say in which folder to unpack Sparkle."}
kept="$(dirname "$0")/../build/sparkle"
archive="$kept/Sparkle-$version.tar.xz"
mkdir -p "$kept" "$folder"

if [ ! -f "$archive" ]; then
  # A name of its own, because several builds may download at once.
  download=$(mktemp "$kept/download.XXXXXX")
  trap 'rm -f "$download"' EXIT
  if ! curl --fail --silent --show-error --location --proto '=https' --output "$download" "$address"; then
    echo "Sparkle $version could not be downloaded from $address. The build needs the internet once, for this file. Connect and run it again." >&2
    exit 1
  fi
  mv "$download" "$archive"
fi

if ! echo "$checksum  $archive" | shasum --algorithm 256 --check --status; then
  rm "$archive"
  echo "The archive of Sparkle $version has the wrong checksum, so it was deleted and nothing was unpacked. Run it again to download a new one. If that fails too, do not build, because the file is not the one that was tested." >&2
  exit 1
fi
tar -xf "$archive" -C "$folder" ./Sparkle.framework ./LICENSE ./bin
