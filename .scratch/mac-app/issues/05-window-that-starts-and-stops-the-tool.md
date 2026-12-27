# Does the Swift window work around the current code?

Type: prototype
Label: wayfinder:prototype
Status: resolved
Blocked by: 01

## Question

Build a rough Swift app that starts the Python files with Resolve's Python, shows the page in a web view, and stops the process on quit. Does everything the page does in a browser also work there: preview playback with sound, number keys, the dialogs, seeking? Does the process always stop, even after a crash? How is a free port chosen?

## Comments

### 2026-12-27: prototype built, waiting for the user to try it

Prototype: `prototype-mac-window/` on branch `prototype/swift-window` (commit 174913b). Run `./build.sh` in that folder. It keeps answers in a temporary folder and refuses to create timelines.

Tested on this Mac (macOS 27, Resolve 21.2.2), with the app ad hoc signed, hardened runtime on, no entitlements, opened through LaunchServices:

- Resolve's Python started from the app, connected to Resolve and read 13 timelines and 233 clips.
- Previews play by themselves and are not muted. Keys 1, 2, arrows, space, S, M and G work, and so do clicks on the progress bar, the dialogs, Escape and the overview. These were real key and mouse events sent inside the app.
- Python and ffmpeg stopped after quitting, closing the window, a crash and a forced kill, each while a preview was being made. Python holds one end of a pipe and exits when the app's end closes.
- Port 0 lets macOS choose a free port. Python prints it and the app opens it. Four copies ran at once on four ports.
- The app is 232 KB without a preview maker. Its signature stayed valid after use.
- Passing the folder with a `__main__.py` to Resolve's Python solves the import problem. `select_tool.py` did not need a change.

Not tested: whether sound is audible, the timeline menu, dragging on the progress bar, a notarized copy, footage on an external drive, and quitting while a clean timeline is being created (see "What happens when the window closes or Resolve quits?").

## Answer

Yes. The app is a small Swift window around the current Python code. The user tried the prototype on 2026-12-27 and said it works well.

The spec takes these parts from the prototype:

- **Start.** The app finds Resolve by its bundle identifier and runs `ResolvePython -B <folder>`, where the folder inside the app holds `__main__.py`, `select_tool.py`, `resolve_ops.py` and `index.html`.
- **Port.** Python binds to port 0 on 127.0.0.1, prints the port, and the app loads the page from it.
- **Stop.** The app holds one end of a pipe to Python. When the app ends in any way, Python stops the running preview and exits.
- **Page.** A `WKWebView` that allows playback without a click, so sound is on from the first clip.
- **Signing.** Hardened runtime on, no App Sandbox, no entitlements.

The user did not comment on sound, the timeline menu or dragging separately. A notarized copy and footage on an external drive are still untested.
