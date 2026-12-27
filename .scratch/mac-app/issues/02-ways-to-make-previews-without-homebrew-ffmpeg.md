# What can replace the Homebrew ffmpeg?

Type: research
Label: wayfinder:research
Status: claimed

## Question

Savinci uses ffmpeg to turn a part of a clip into a small H.264 preview (`Previews._start` in `select_tool.py`). The Homebrew copy is a GPL build that links to libraries on this Mac, so it cannot ship as it is.

Compare a minimal LGPL ffmpeg build with Apple's AVFoundation. For each: which camera formats it reads (including Panasonic 10-bit 4:2:2 H.264 in MOV, HEVC, ProRes, Blackmagic RAW), licence duties for a free public app, approximate size, and signing needs.
