# Can a signed Mac app run Resolve's Python?

Research for ticket 01, done on 2026-12-27 with Resolve Studio 21.2.2 and macOS 27.2.1 on Apple silicon.

Each finding is marked **Documented**, **Observed** (seen on this Mac), **Inferred** or **Untested**.

## Short answer

Yes, as far as the documentation and a partial test show. Ship Savinci outside the Mac App Store, signed with Developer ID, with the hardened runtime on and the App Sandbox off.

- Swift's `Process` can start `ResolvePython`. A small test program with the hardened runtime and no entitlements did so. It was signed ad hoc, not notarized, and ran from a command line.
- Nothing found requires an entitlement for this. Blackmagic's program already carries the exceptions it needs.
- macOS may ask the user for access to footage on removable drives, network drives, Desktop and Documents. The request should name Savinci.
- Find Resolve by its bundle identifier, not by a fixed path.
- Resolve's Python will change. Blackmagic says it upgrades the interpreter regularly.

**The current code does not start as it is.** `ResolvePython select_tool.py` stops with `No module named 'resolve_ops'`. See "Python runs isolated" below. The fix is small.

The full chain is untested: a notarized app, opened from Finder, starts Python, reaches Resolve and reads a file on an external drive.

## Starting another developer's program

- **Documented.** `Process` lets a program "run another program as a subprocess". Its page states no rule about who signed that program. [Process](https://developer.apple.com/documentation/foundation/process)
- **Documented.** The hardened runtime protects a process against code injection, library hijacking and memory tampering. Its listed exceptions cover memory, libraries, debugging and resources such as the camera. None is about starting a subprocess. [Hardened Runtime](https://developer.apple.com/documentation/security/hardened-runtime)
- **Documented.** Library validation limits the libraries a process loads to those signed by Apple or by the same team as the main executable. [Disable Library Validation Entitlement](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.cs.disable-library-validation) **Inferred.** Savinci starts Python as a separate process, so this check applies to Python, not to Savinci. Loading `libpython` or `fusionscript.so` into the Swift process would be different and would need the exception.
- **Documented.** A developer can restrict which parent process may start a program. If the restriction is not met, macOS does not run the program. [Defining launch environment and library constraints](https://developer.apple.com/documentation/security/defining-launch-environment-and-library-constraints)
- **Observed.** The signature of `ResolvePython` 21.2.2 contains no such restriction. Blackmagic could add one in a later version.
- **Documented.** Notarization requires Developer ID signing, the hardened runtime and a secure timestamp on the executables you distribute. [Notarizing macOS software](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) **Inferred.** Savinci does not distribute `ResolvePython`, so it is not part of Savinci's submission.

What the installed interpreter looks like (**Observed** with `codesign`, `spctl`, `otool` and `xattr`):

| Item | Value |
| --- | --- |
| Signed by | Developer ID Application: Blackmagic Design Inc (9ZGFBWLSYP) |
| Identifier | `com.blackmagic-design.resolve.python` |
| Hardened runtime | On |
| Entitlements | `cs.allow-unsigned-executable-memory`, `cs.disable-library-validation` |
| App Sandbox entitlement | None |
| Processors | arm64 and x86_64 |
| Quarantine flag | None on this Mac |

`spctl` reports the whole Resolve app as "Notarized Developer ID". It reports `ResolvePython` alone as "rejected (the code is valid but does not seem to be an app)". That answer is about the file type. The program still ran.

### The test

**Observed.** A Swift command-line program was built, signed ad hoc with the hardened runtime and given no entitlements. It found Resolve by bundle identifier and started `ResolvePython` with `Process`. Python 3.14.4 ran as arm64, its standard library loaded, and `import DaVinciResolveScript` loaded Blackmagic's library. The test did not connect to Resolve.

## Python runs isolated

**Observed.** A file named `ResolvePython._pth` sits next to the interpreter. Python starts with `isolated=1`, `safe_path=True` and `ignore_environment=1`. Resolve's README does not mention this. It has three effects:

1. The script's own folder is not on the import path. `select_tool.py` cannot import `resolve_ops.py`.
2. `PYTHONPATH` is ignored. Setting it did not help.
3. Other `PYTHON...` variables are ignored too. Use command-line options instead.

Two ways to start worked:

- `ResolvePython -c "..."` with code that adds Savinci's folder to `sys.path` and then runs `select_tool`. Tested with the real `select_tool.py --help`, which exits before it contacts Resolve.
- Passing a folder that contains `__main__.py`. Tested with sample files only.

Adding Savinci's folder to `sys.path` at the top of `select_tool.py`, before the import, should also work. That was not run.

The map says the current code ran on this Python from a terminal. The plain command fails here, so that check must have started it in some other way.

Pass `-B` as well. It stops Python from writing `__pycache__` files into Savinci's app, where an added file can break the signature. For the same reason `data/`, which the script now creates next to itself, has to move out of the app. Ticket 07 covers the new location.

## App Sandbox

Leave it off.

- **Documented.** Only the Mac App Store requires the App Sandbox. [App Sandbox](https://developer.apple.com/documentation/security/app-sandbox) The notarization requirements do not list it. [Notarizing macOS software](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)
- **Documented.** Child processes made with `Process` inherit the parent's sandbox. [Process](https://developer.apple.com/documentation/foundation/process) Python and the preview maker would have the same limits as Savinci.
- **Documented.** A sandboxed app cannot use its user-selected file entitlements to run programs outside its bundle, its container or its app group containers. [Accessing files from the macOS App Sandbox](https://developer.apple.com/documentation/security/accessing-files-from-the-macos-app-sandbox)
- **Documented.** A sandboxed app reaches other files through entitlements or user choice, for example an open panel (same page). **Inferred.** Savinci gets footage paths from Resolve, so the user would have to choose the folders again.
- **Untested.** Whether a sandboxed app can start `ResolvePython` at all. The pages above make it a poor fit but do not name this case. Blackmagic's `sitecustomize.py` has a workaround for Python running inside a sandbox, so they expect some sandboxed use.

## Entitlements

**Inferred** from the documents above, and consistent with the test: Savinci needs no hardened runtime exceptions and no resource entitlements to start Python and read files. Add none until a test shows a need. Apple says to use only the ones that are "absolutely necessary". [Hardened Runtime](https://developer.apple.com/documentation/security/hardened-runtime)

The Apple Events entitlement is needed only if Savinci later controls another app with AppleScript. The current code does not.

## Permission requests

**Documented.** These apply without the App Sandbox. The first time an app opens a file in one of these places without the user having picked it, macOS asks. It remembers the answer. An explanation text is optional but "highly recommended".

| Where the footage is | Info.plist key |
| --- | --- |
| Removable drive | [NSRemovableVolumesUsageDescription](https://developer.apple.com/documentation/bundleresources/information-property-list/nsremovablevolumesusagedescription) |
| Network drive | [NSNetworkVolumesUsageDescription](https://developer.apple.com/documentation/bundleresources/information-property-list/nsnetworkvolumesusagedescription) |
| Desktop | [NSDesktopFolderUsageDescription](https://developer.apple.com/documentation/bundleresources/information-property-list/nsdesktopfolderusagedescription) |
| Documents | [NSDocumentsFolderUsageDescription](https://developer.apple.com/documentation/bundleresources/information-property-list/nsdocumentsfolderusagedescription) |
| Cloud storage such as iCloud Drive | [NSFileProviderDomainUsageDescription](https://developer.apple.com/documentation/bundleresources/information-property-list/nsfileproviderdomainusagedescription) |

Apple's removable drive page gives a USB thumb drive as its example. It does not say how it treats an external SSD.

**Who the request names.**

- **Documented by Apple support staff on the developer forum.** When a helper triggers a request, macOS looks for the app responsible for it. The intended result is one request with the app's name, recorded for the whole app. The link can break if the child does something unusual, such as detaching itself from its parent. [On File System Permissions](https://developer.apple.com/forums/thread/678819)
- **Documented, same source.** The remembered answer depends on a stable signing identity. Unsigned or ad hoc signed builds ask again and again.
- **Inferred.** Python and the preview maker should therefore count as Savinci. Keep them as ordinary children that end with the app. Permission the user gave Resolve does not carry over, because Savinci starts Python, not Resolve.

If the user refuses, opening the file fails with `EPERM` (same forum post). Savinci needs a message for that case. Ticket 06 covers it.

**Local network.** **Documented.** The local network request is about addresses on a network with a broadcast-capable interface, such as Wi-Fi or Ethernet. [TN3179](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy) **Inferred.** Savinci's server listens on `127.0.0.1` only, so it should not cause this request. **Untested.** Whether Blackmagic's library does something that causes it when it connects to Resolve.

## Resolve in another folder

- **Documented.** Resolve's README gives one macOS location: `/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Applications/ResolvePython`. It does not discuss any other.
- **Documented.** `NSWorkspace` returns the location of an app by its bundle identifier, or `nil`. If there are several copies it picks one by "various heuristics". [urlForApplication(withBundleIdentifier:)](https://developer.apple.com/documentation/appkit/nsworkspace/urlforapplication(withbundleidentifier:))
- **Observed.** The identifier is `com.blackmagic-design.DaVinciResolve`, and the lookup found the installed app.
- **Observed.** The built-in `DaVinciResolveScript.py` finds Blackmagic's library relative to the interpreter, unless `RESOLVE_SCRIPT_LIB` is set. In a copy of the interpreter in another folder, Python started and looked for the library in the new place. The library did not load, because the copy left out other files from Resolve. A complete moved Resolve is untested.
- **Observed.** The older module in `/Library/Application Support/.../Scripting/Modules` has the `/Applications` path written into it. `resolve_ops.py` adds that folder to the end of the path, so the built-in module is found first. The app does not need that line.

Recommended order: use the running Resolve if there is one, then the `NSWorkspace` result, then ask the user to choose. Check that the version is 21.1 or later and that `ResolvePython` exists. Remove `RESOLVE_SCRIPT_LIB` from the environment passed to Python, so an old setting cannot point to another copy.

## Changes between Resolve versions

- **Documented.** "DaVinci Resolve 21.1 and above includes a custom Python 3.14 distribution." `import DaVinciResolveScript` works without setup. `pip`, `TK` and `IDLE` are not supported.
- **Documented.** "These interpreters will be upgraded regularly as part of the application's development." The README does not promise to stay on 3.14 or to keep the path.
- **Documented.** The changelog notes built-in Python support at 21.1. It lists no interpreter changes through 21.2.2. It does list API changes, for example database functions deprecated in 21.2.1.

Sources: `README.md` ("Built-in Python and LuaJIT Interpreters") and `CHANGELOG.md` in `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/`.

What this means for Savinci (**Inferred**):

- Use only the standard library and plain Python files. Compiled packages can stop working when the Python version changes.
- Use the documented path in `Contents/Applications`. On this Mac it is a link into `Contents/Resources`, and that target is not documented.
- Do not copy the interpreter into Savinci. It would not follow Resolve's updates, and the right to redistribute it was not checked.
- Test each new Resolve version.

**Documented.** Scripts also need Resolve to be running and external scripting to be set in Preferences > System > General (same README).

## Open questions

These need a real test. The first four need a Developer ID certificate, which this Mac does not have.

1. Does a notarized Savinci, downloaded and opened from Finder, start `ResolvePython` without a Gatekeeper message about it?
2. Does Python started that way connect to Resolve and read a timeline?
3. Do requests for drives and folders name Savinci when Python or the preview maker opens the file? Does an answer survive an update of Savinci?
4. Does an external SSD count as a removable drive? Test a USB drive, an SSD and a network drive.
5. Does connecting to Resolve cause a local network request?
6. Does everything work with a complete Resolve in another folder, or with two copies installed?
7. What happens if Resolve is updated while Savinci is running?

An unnotarized app signed ad hoc can give an early answer to questions 2 and 5.
