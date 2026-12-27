# Rejectotron 3000 as a shareable Mac app

Label: wayfinder:map

## Destination

A written spec, `.scratch/mac-app/spec.md`, for a free, publicly downloadable Rejectotron 3000 app with its own window. A later session can build from it with no decisions left open.

## Notes

- Domain: DaVinci Resolve scripting, macOS app packaging. Use the terms in `GLOSSARY.md`.
- Skills for every session: `grilling` and `domain-modeling`.
- Settled while charting: the first version requires Resolve Studio 21.1 or later and a Mac with Apple silicon. It is free.
- Starting point: a small Swift app around the existing `select_tool.py`, `resolve_ops.py` and `index.html`, run by the Python inside Resolve. Checked on 2026-12-27: the current code runs on that Python (3.14.4, Resolve 21.2.2) from a terminal and reads a timeline, but only when its folder is added to `sys.path` first. `ResolvePython select_tool.py` alone fails. Starting it from a Mac app works too.
- The app is named Rejectotron 3000. It was called Savinci before 2026-12-27, so resolved tickets and the project folder still use that name. The page title, README and script messages still say "Select tool", and the build renames them.
- This Mac has the Command Line Tools, no full Xcode, and no code signing identity.
- Never change the user's Resolve timelines or `data/` while working on a ticket.

## Decisions so far

<!-- one line per resolved ticket -->

- [Can a signed Mac app run Resolve's Python?](issues/01-run-resolve-python-from-a-signed-app.md): yes on paper and in a partial test, outside the App Sandbox. The start command needs a small fix, and nothing may be written inside the app.
- [What can replace the Homebrew ffmpeg?](issues/02-ways-to-make-previews-without-homebrew-ffmpeg.md): AVFoundation or a minimal LGPL ffmpeg. The first can read Blackmagic RAW through Blackmagic's extensions, the second reads MXF. Both still need a test on real footage.
- [How can a free Mac app be distributed and updated?](issues/03-ways-to-distribute-and-update.md): a notarized disk image on GitHub Releases with Sparkle is the recommended route. It costs 99 USD a year.
- [Does the name Savinci carry a trademark risk?](issues/04-risk-of-the-name-savinci.md): yes, open risks from Blackmagic's DaVinci marks and from a pending Slovak application for the same word, SAVinci.
- [What is the app's public name?](issues/11-name-source-and-licence.md): Rejectotron 3000. A search of the EU trademark register is still to do before release.
- [Does the Swift window work around the current code?](issues/05-window-that-starts-and-stops-the-tool.md): yes. A small Swift app runs the unchanged code with Resolve's Python, and Python stops however the app ends.
- [Do both preview makers work on real footage?](issues/12-make-a-real-preview-both-ways.md): yes on the project's Panasonic and DJI files. AVFoundation was about three times faster on Panasonic. Blackmagic RAW needs an extension that is off on this Mac.

## Not yet specified

- Testing on other people's Macs: footage formats, large projects, and who tries it before release.
- Keeping up with Resolve updates that change its scripting or its Python version.
- A test of a notarized copy opened from Finder, with footage on an external drive. It needs a Developer ID certificate first.
- The icon, the download page, the instructions, and where users report problems.

## Out of scope

- Building the app. The map ends at the spec.
- Resolve versions before 21.1, and the free version of Resolve.
- Intel Macs, Windows and Linux.
- Payments and licence keys.
