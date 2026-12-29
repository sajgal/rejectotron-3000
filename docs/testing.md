# Tests

`python3 test_all.py` runs every test file except `test_resolve.py`, in parts at the same time. It finds new test files and cases by itself. If a part fails, it prints the names of the failed cases at the end, and the path of a temporary file with the output. For a part that crashed or took too long, it prints all of its cases and the end of the output. It also fails if it ran fewer or more cases than the files have. You can also run each file alone.

`python3 test_server.py` starts the server as the app and as the terminal script, and sends it requests. It also edits the timeline of a stand-in for Resolve and checks that decisions and previews do not wait while that is read, and that still frames wait only briefly. It takes functions away from the stand-in and checks that the app hears of it, and it checks that the list of functions in `resolve_ops.py` has every one that the code uses. It also compiles the preview program and tries it on generated films, and it compiles and tries the part of the app that chooses the message for the state of Resolve. It does not need Resolve or ffmpeg.

`python3 test_project_switch.py` checks when `test_resolve.py` may switch projects and that it finds the way back. It does not need Resolve.

`python3 test_page.py` loads the page in the app's own web view, with `Page.swift`, `Screen.swift`, `Quitting.swift`, the two files that run Python and a stand-in for Resolve. It checks that the page returns to the right clip after a message and after it loads again. It edits and deletes the timeline and changes the project, and checks that the page follows. It also makes previews fail, checks the line and button on the clip, and checks that the clip plays once the cause is gone. It quits the app during a creation and checks that the app waits, and that it stays open after a failure. It also lets the app start Python itself, ends that process at different moments, and checks what comes back. It also checks that no two functions of the page have the same name. You see no window, and it does not need Resolve.

`python3 test_build.py` builds the public app and its disk image from a copy of the code, so `build/` stays as it is. It checks that no build leaves a disk image attached. It opens the image, copies the app out and checks the signature, the bundle identifier, the version, the commit, the sizes and colours of the icon, that the app has its licence texts, and that the program has the notice for the About window. It also checks that Sparkle is unchanged, that the appcast is signed, and that a build without a key, with a wrong key, with a wrong archive of Sparkle or with uncommitted files stops. It signs with a key that it makes itself. It needs `rsvg-convert` and a macOS with `diskutil image attach`. It does not start the app and does not need Resolve.

`python3 test_update.py` builds two test versions and lets Sparkle update the first one from an address on this Mac. It checks that the update installs with a valid signature, and that three updates with a wrong signature are refused. You see no window. It does not start the app and does not need Resolve.

`python3 test_help.py` checks that the Help menu has its two items, and it checks their addresses with the four versions. It does not click the items. It also checks `LICENSE` and the beginning of `README.md`, and that the form in `.github/ISSUE_TEMPLATE/` has a field for each version. It opens no browser and does not need Resolve. GitHub reads the form only from `main`, so look at it there after a change.

`python3 test_website.py` checks that the website loads nothing from another address, that its files exist, that each PNG picture has the size that the page gives, that the page says how to pick and reject, and that the download button is green and has the version from `mac/Info.plist`. It also checks that the workflow starts only by hand and publishes only `website/`. It does not need Resolve or internet.

`python3 test_private.py` checks that no file that git publishes has a path of a Mac, a drive name or an email address. It allows the placeholders `DRIVE` and `example.com`. It does not look at pictures, issues or names. It does not need Resolve.

## What the hidden window cannot show

`test_page.py` loads the page in a window outside the screen. WebKit treats that one differently from the window of the app:

- An SVG filter on the video worked there, and WebKit ignored it in the app.
- Animations stand still. Set `currentTime` of `getAnimations()` to see a later moment.
- A jump in a paused video never finishes, so `seeked` never comes. Send that event yourself.
- `requestAnimationFrame` runs less than once per second. `requestVideoFrameCallback` follows the video.

After a change to how the page looks or plays, also take a screenshot of a test build before you commit. "Try the app by hand" below says how.

## Before a push

While you work, run single cases, such as `python3 test_page.py -k lut`. The push runs all of them.

Run builds and tests one after the other. During a build, cases that wait for a process can run out of time.

`.githooks/pre-push` runs `test_all.py` and stops the push if a test fails. It tests the files as they are in the folder, also changes that are not committed. A push that only deletes branches runs no tests. Turn the hook on once in each clone:

```bash
git config core.hooksPath .githooks
```

## After a Resolve update

With Resolve open, run:

```bash
python3 test_resolve.py
```

If it passes and the version is newer than `newestTestedVersion` in `mac/app/ResolveCheck.swift`, write the new version there. That is the only place that holds it. Do not raise it before the script has passed.

The script makes its own project, "Rejectotron 3000 test", with generated clips. It tries the code there, creates a clean timeline, prints how long that took, and exits with an error if a check fails. Afterwards your project and timeline are open again. If the test project was open already, it stays open, and the script says so at the start. Do not use Resolve while it runs.

It switches projects only when that is safe. It stops without changing anything if:

- a render is running
- Live Save is off
- other people can work in the open project
- the open project has content but was never saved
- the open project is in a folder that the Project Manager does not show

If the open project is empty and was never saved, Resolve does not keep it. The script then opens a new empty one with the same name.

`--only TEXT` runs the checks with that text in their title. `--clips 500` without `--hold` only measures a timeline of 500 clips: the check that runs every 2 seconds, the update after an edit, how long still frames wait meanwhile, and a clean timeline.

## Try a Resolve function

To find out what Resolve does, write a Python file and run it in the test project:

```bash
python3 test_resolve.py --try /tmp/lab.py
```

The file finds `bench`, `ops` and `select_tool`. `bench` is the `Bench` of `test_resolve.py`, with the test project open and empty and the test film imported. For example:

```python
timeline = bench.example()
clip = ops.judged_items(timeline)[0]
print(clip.SetEnd(timeline.GetStartFrame() + 24), clip.GetSourceEndFrame())
```

The script switches projects only when that is safe, as above. Afterwards it deletes the test timelines and opens your project again, also if the file raises an error. If Resolve stopped answering while the file ran, the script says so. If Resolve is closed then, the next run deletes the test timelines.

## Try the app by hand

With Resolve open, run:

```bash
python3 test_resolve.py --hold
```

It opens the test project with two timelines of generated clips, "Rejectotron check example" and "Rejectotron check second". Control-C deletes every timeline in the test project, also the clean timelines you made there, and opens your previous project again. Keep the test project open until then. If nothing goes wrong, the last line that the script prints says which project is open.

`--hold --clips 500` opens one timeline of 500 clips instead, "Rejectotron check long". Creating a clean timeline from it takes several seconds, long enough to quit Resolve or the app meanwhile. If you quit Resolve, open it again before you press Control-C. The script then connects again, deletes the test timelines and opens your project. It does not switch away from a project that is not safe to leave. If Resolve is still closed, the next run deletes the test timelines.

To leave an unfinished timeline behind, quit Resolve once it shows a name with "(unfinished)". Or end the Python process of the app once `unfinished timelines.json` in the data folder of the test build has an ID. With 500 clips that was 4.6 seconds after the start. Before that, the file has the name of the timeline that Resolve is still making. If you end Python then, the app has to find the timeline by that name.

After you quit Resolve and open it again, this opens the test project, while `--hold` still waits in its own terminal. It does not switch away from a project that is not safe to leave:

```bash
python3 test_resolve.py --reopen
```

`--hold --other-project` shows what the app does when another project is opened. It opens a second project, "Rejectotron 3000 other test", first without a timeline, then with "Rejectotron check other", a timeline of 4 clips. Then it goes back to the test project, deletes the second project and waits for Control-C as usual. It prints each step with its time. A step lasts 20 seconds, or as long as you say: `--other-project 40`. The app shows "Open a timeline in Resolve" only after 10 seconds, so use more than that to see it. If the script is cut off, the next run deletes the second project. It goes by the saved ID, so it never deletes a project that it did not make, and it keeps one that holds anything else.

To try your own footage, add `--film PATH` to `--hold`, once for each film. It opens one timeline with about 3 seconds of each, "Rejectotron check films", and only reads the files.

To try a disconnected drive, put a film on a small disk image and eject that, because Resolve keeps the films of an open project in use and macOS may then refuse to eject their drive. Bring the app to the front before you time anything, because macOS slows the page down while the window is hidden. macOS asks about access to a drive again after each build, because the app then has a new signature.

A test build can show the screens for a missing or old Resolve without a change to the real one. Write `not installed` or a version such as `21.1` into a file, and start the app with its path. If you change the version while the app is open, Python starts again, as after an update of Resolve. Empty the file to go back to the real Resolve:

```bash
open --env FAKE_RESOLVE=/tmp/fake-resolve "build/test/Rejectotron 3000.app"
```

A test build writes a log to standard error: each new state of Resolve, each event from the page, each start and stop of Python with its process ID, each step of quitting, and each address that the Help menu opens, with the time. It has IDs and versions, and no clip, project or file names. The public app writes nothing. To write the log to a file:

```bash
open --stderr /tmp/rejectotron.log "build/test/Rejectotron 3000.app"
```

To see what the public app did, look at the times and the number of decisions in the files in `~/Library/Application Support/io.github.sajgal.rejectotron3000/`. Do this before you write down a trial as passed.

To see the screen for a missing function, copy the built app, add a name that does not exist to `REQUIRED_FUNCTIONS` in `Contents/Resources/app/resolve_ops.py` of the copy, and sign the copy again with `codesign --force --sign - --entitlements mac/entitlements.plist --options runtime`. "Check for Updates" is gray in a test build without an update address.

The entry `try-page` in `.claude/launch.json` runs the terminal script on port 8766 from a copy in `build/try`. The copy has its own `data/` folder, so your decisions stay as they are.

An agent that uses computer-use needs full-screen control to open the timeline menu in the app. For the rest, the tools that work in the background are enough: `app_screenshot` also shows the video while the app is behind other windows, and `app_click` presses a button by its `element_index`. Use `local.rejectotron.dev` as the app, because the public app has the same name.
