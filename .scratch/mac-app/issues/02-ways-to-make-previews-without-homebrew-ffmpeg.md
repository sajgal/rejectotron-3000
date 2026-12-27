# What can replace the Homebrew ffmpeg?

Type: research
Label: wayfinder:research
Status: resolved

## Question

Savinci uses ffmpeg to turn a part of a clip into a small H.264 preview (`Previews._start` in `select_tool.py`). The Homebrew copy is a GPL build that links to libraries on this Mac, so it cannot ship as it is.

Compare a minimal LGPL ffmpeg build with Apple's AVFoundation. For each: which camera formats it reads (including Panasonic 10-bit 4:2:2 H.264 in MOV, HEVC, ProRes, Blackmagic RAW), licence duties for a free public app, approximate size, and signing needs.

## Answer

Two options can replace the Homebrew ffmpeg on paper. Neither has made a preview yet.

- **AVFoundation** covers H.264, HEVC and ProRes with nothing to bundle. It needs a small Swift helper. It does not list MXF as a supported type on this Mac. It can read Blackmagic RAW through extensions that come with Blackmagic RAW Player.
- **A minimal LGPL ffmpeg** covers H.264, HEVC, ProRes and MXF, and keeps today's command almost unchanged. It cannot read Blackmagic RAW. It adds source and licence notices, a build to maintain, and more code to sign.

Open conflict: `select_tool.py` says the M2 does not decode the Panasonic 10-bit 4:2:2 files in hardware, and Apple's macOS 14.6 release notes say Apple silicon does.

Findings and sources: `docs/research/preview-maker.md` on branch `research/preview-maker` (commit 093c065). Read it with `git show research/preview-maker:docs/research/preview-maker.md`.
