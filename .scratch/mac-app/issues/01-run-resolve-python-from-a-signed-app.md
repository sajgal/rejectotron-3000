# Can a signed Mac app run Resolve's Python?

Type: research
Label: wayfinder:research
Status: resolved

## Question

Savinci's Swift app should start its Python files with the interpreter inside Resolve (`DaVinci Resolve.app/Contents/Applications/ResolvePython`, Python 3.14, Resolve 21.1 and later).

What do Apple's rules and Resolve's own documentation say about this? Cover: starting another developer's signed program from a notarized app with the hardened runtime, whether the App Sandbox rules it out, which entitlements or macOS permission prompts apply (including access to footage on external drives), Resolve installed in a different folder, and what Resolve says about the interpreter changing between versions.

## Answer

Yes, as far as the documentation and a partial test show. A small Swift command-line program with the hardened runtime and no entitlements started Resolve's Python and loaded Blackmagic's scripting library. It did not connect to Resolve.

- Leave the App Sandbox off. No entitlements should be needed.
- macOS may ask for access to footage on removable drives, network drives, Desktop and Documents. The app needs the matching Info.plist texts.
- Find Resolve by its bundle identifier, `com.blackmagic-design.DaVinciResolve`.
- Blackmagic upgrades the interpreter regularly, so use only the standard library.
- Resolve's Python runs isolated and leaves out the script's folder. `ResolvePython select_tool.py` fails with `No module named 'resolve_ops'`. Starting it with `-c` code that adds the folder to `sys.path` works.
- Files written inside a signed app break its signature. Pass `-B`, and keep `data/` outside the app.

Untested: a notarized app opened from Finder that starts Python, connects to Resolve and reads footage on an external drive.

Findings and sources: `docs/research/run-resolve-python.md` on branch `research/run-resolve-python` (commit 8036490). Read it with `git show research/run-resolve-python:docs/research/run-resolve-python.md`.
