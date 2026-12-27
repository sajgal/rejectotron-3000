#!/bin/bash
# PROTOTYPE, throwaway. Makes the two pictures in shots/.
cd "$(dirname "$0")"; T=$(mktemp -d)
shot(){ "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --user-data-dir="$T/c" --hide-scrollbars --force-device-scale-factor=1.5 --window-size=900,$3 --screenshot="$T/$1-$2.png" "file://$PWD/index.html?variant=$1&state=$2&shot" >/dev/null 2>&1; }
label(){ magick "$T/$1.png" -bordercolor '#555' -border 20 \( -size 1390x60 xc:'#555' -font /System/Library/Fonts/Helvetica.ttc -pointsize 40 -fill white -gravity west -annotate +20+0 "$2" \) +swap -append "$T/$3.png"; }
n=0; for x in "A|A. One message" "B|B. Checklist" "C|C. Message and picture"; do n=$((n+1)); shot ${x%%|*} blocked 640; label ${x%%|*}-blocked "${x#*|}" L$n; done
magick "$T"/L[1-3].png -append shots/layouts.png
n=0; for x in "missing|1. Not installed" "old|2. Older than 21.1" "closed|3. Closed" "starting|4. Starting" "blocked|5. Setting off, or the free version" "timeline|6. No project or timeline open"; do n=$((n+1)); s=${x%%|*}; h=300; [ $s = blocked ] && h=460; shot A $s $h; label A-$s "${x#*|}" S$n; done
magick "$T"/S[1-6].png -append shots/all-screens.png; rm -rf "$T"
