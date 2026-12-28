# Rejectotron 3000

Go through the clips of a DaVinci Resolve timeline, answer yes or no to each, then create a new timeline without the rejected ones.

It is a free Mac app, now in beta. To download it and see how it works, go to [the website](https://sajgal.github.io/rejectotron-3000). This page is for people who want to build the app, or use the terminal script, which needs no build.

The app and the terminal script need DaVinci Resolve Studio 21.2.2 or later, with Preferences > System > General > "External scripting using" set to Local. The free version of Resolve does not work.

Rejectotron 3000 works with DaVinci Resolve Studio. It is an independent app, not affiliated with or endorsed by Blackmagic Design. DaVinci Resolve is a trademark of Blackmagic Design.

To report a problem, choose Help > Report a Problem in the app, or [use the form on GitHub](https://github.com/sajgal/rejectotron-3000/issues/new/choose). Reports are public, so leave out client and project names.

## Mac app

The app needs macOS 15 or later on a Mac with Apple silicon.

To build it you need the Command Line Tools, a macOS with `diskutil image create from`, and `rsvg-convert`, which draws the icon. If `rsvg-convert` is missing, the build stops and says so. `brew install librsvg` installs it. The finished app does not need it. The first build also downloads [Sparkle](https://sparkle-project.org), which updates the app, and checks its checksum. Later builds need no internet.

Get the code:

```bash
git clone https://github.com/sajgal/rejectotron-3000.git
```

```bash
cd rejectotron-3000
```

Build the app:

```bash
mac/build.sh
```

This makes a test build in `build/test`. It has its own bundle identifier, `local.rejectotron.dev`, so it never touches the decisions of the public app. `mac/build.sh --release` makes the public app in `build/release`. It needs the key from "Updates" below. Both folders also get the disk image `Rejectotron-3000.dmg`, with the app and a shortcut to Applications. The build uploads nothing.

The icon is `mac/icon.svg`. The 16 pixel size has its own drawing, `mac/icon-16.svg`, because the X is not readable when the large one is made that small.

Open the app and Resolve in any order. If the app cannot show clips, the window says why and what to do. It checks every 2 seconds and goes on by itself once a timeline is open. After Resolve quits and comes back, the app returns to the same timeline and clip. Decisions are in `~/Library/Application Support/<bundle identifier>/` and previews in `~/Library/Caches/<bundle identifier>/previews/`. File > Delete Previews deletes the previews and keeps the decisions.

Closing the window quits the app. If a clean timeline is being created, the window says "Finishing your clean timeline", and the app quits once it is done. If the creation fails, the app shows the error and stays open. If you force the app to quit during the creation, its Python process finishes the timeline and then ends. If Resolve hangs during the creation, force Resolve to quit. The creation then fails, and you can quit the app.

If the app's Python process stops by itself, the app starts it again and returns to the same timeline and clip. Sound, preview speed and the overview stay as you left them. If decisions were not saved, it returns to the first of those clips, in the review and without the decision. It does this up to 3 times in 5 minutes. After that, a message says that Rejectotron 3000 stopped working, and "Try Again" starts over. If Python stops while it creates a clean timeline, the app does not create it again. It says that the timeline was not created and asks whether to delete the unfinished one.

One copy of the app runs at a time. A second one brings the window of the first to the front and quits. A test build and the public app count as two apps, so both can run at once.

The app makes its previews with a small Swift program, `mac/preview/main.swift`, and never uses ffmpeg. Blackmagic RAW clips play if Blackmagic RAW Player is installed and its three switches are on in System Settings > General > Login Items & Extensions. MXF clips do not play.

Help > Report a Problem opens the form on GitHub in your browser. The app fills in its own version, the versions of Resolve and macOS, and the model and chip of your Mac. If Resolve is not installed, its version is "not found". The app adds nothing else. GitHub gets these four when the page opens, and your report becomes public when you send it. Help > Rejectotron 3000 Website opens the website.

### New versions of Resolve

The app accepts every version of Resolve from 21.2.2 on, and shows no notice for one that nobody has tested. Once for each start of Resolve, it checks that Resolve has every function that the code uses. It checks the functions of timelines and clips once a timeline with a clip is open. If one is missing, the window says "Rejectotron 3000 does not work with Resolve 21.3 yet", with the version on your Mac and the button "Check for Updates". Your decisions stay saved.

The same message appears if the app's Python process never starts and Resolve is newer than the newest version that was tested. With a tested version, the message with "Try Again" appears. When Resolve comes back with another version, the app starts Python again and repeats the check. If Python never started, it also tries again when the same version of Resolve was opened again.

### Updates

The app looks for a new version once a day. You can turn that off with "Check for Updates Automatically" in the app menu, or look at once with "Check for Updates". Nothing installs until you click Install. Your decisions stay, because they are outside the app. macOS asks for access to your drives again after an update.

If a clean timeline is being created when you click "Install and Relaunch", the app finishes it first, says "Finishing your clean timeline", and then installs the update. If the creation fails, the app shows the error and stays open. The update then installs when you quit, and the app opens again. To install it sooner, choose "Check for Updates" again.

The app installs only updates that are signed with one private key. Its public key belongs in `mac/update-public-key.txt`. A release build stops until that file has the key, which step 2 below writes there.

**Make the key.** Do this once. If the private key is lost, nobody can get another update from inside the app. Everyone has to download the next version by hand.

1. Unpack Sparkle's tools and make the key. The private key goes into your Keychain, never into a file here:

   ```bash
   mac/get-sparkle.sh build/sparkle-tools
   ```

   ```bash
   build/sparkle-tools/bin/generate_keys --account rejectotron-3000
   ```

2. Write the public key into the repository, and commit that file:

   ```bash
   build/sparkle-tools/bin/generate_keys --account rejectotron-3000 -p > mac/update-public-key.txt
   ```

3. Copy the private key to a place outside this Mac, such as a USB drive. Replace `DRIVE` with its name. Anyone who has this file can sign updates, so do not put it in the repository, an issue or a chat:

   ```bash
   build/sparkle-tools/bin/generate_keys --account rejectotron-3000 -x /Volumes/DRIVE/rejectotron-update-key
   ```

On another Mac, `generate_keys --account rejectotron-3000 -f FILE` puts the key from that copy into the Keychain.

**Build a release.** Set the version in `mac/Info.plist`, both `CFBundleShortVersionString` and `CFBundleVersion`, and on the download button in `website/index.html`. `mac/build.sh --release` then makes `Rejectotron-3000.dmg` and the signed `appcast.xml` next to it. macOS asks whether `sign_update` may use the key. Both files belong in the same GitHub release, unchanged. Until the first release is public, "Check for Updates" in a release build shows an error, and the daily check shows nothing.

**Try an update.** A test build never looks for updates, unless you give it an address on this Mac. Make a key for trials in a temporary folder, build and install the old version, then build the new one and serve it:

```bash
mkdir /tmp/trial && swift mac/update-key.swift make-test /tmp/trial
```

```bash
mac/build.sh --updates-from http://localhost:8000 --key /tmp/trial/TEST-update-key
```

```bash
ditto "build/test/Rejectotron 3000.app" "/tmp/trial/Rejectotron 3000.app"
```

```bash
mac/build.sh --updates-from http://localhost:8000 --key /tmp/trial/TEST-update-key --version 0.9.1
```

```bash
python3 -m http.server 8000 --bind localhost --directory build/test
```

Open the app in `/tmp/trial` and choose "Check for Updates".

## Terminal

The script needs `python3`, which comes with the Command Line Tools, and `ffmpeg`, which makes the previews. `brew install ffmpeg` installs it. The script uses nothing from the app, so you do not have to build that.

Open your project in Resolve, then run this in the folder with the code:

```bash
python3 select_tool.py
```

The page opens at http://localhost:8765 with the timeline you have open. You can pick another one at the top left. Press Control-C in the terminal to stop.

The app and the terminal script can run at once. They do not share decisions. The app makes a secret at each start, and its server refuses every request without it. The terminal script has no secret, so any program on this Mac can use its server while it runs.

## Edits in Resolve

You can edit the timeline in Resolve while the app is open. Within a few seconds the app shows the new list of clips. You stay on the same clip. The video goes on, unless you trimmed that clip or changed its speed.

- New clips have no answer. All others keep theirs, also when you move or trim them.
- A trimmed clip gets a new preview and new still frames.
- After a split, the left part keeps the answer and the right part has none.
- If you delete the clip on screen, the next one appears. If you undo that, it comes back with its answer.

If you delete the timeline on screen, the app says so. It shows the clips again by itself once you undo that. "Show the open timeline" goes on with the timeline that is open in Resolve. The answers of the deleted timeline stay saved.

If you open another project, the app shows the timeline that is open there, and a line names both. When you open the first project again, the app returns to the same timeline and clip. If you open another timeline of the same project, the app stays where it is. Use its timeline menu to switch.

The terminal script does not follow any of this. Reload its page after a change.

## Older versions

If the timeline has a newer version, Rejectotron 3000 warns you when you open it and offers to open the newest one. A yellow bar stays at the top while you work on the older version. It goes by the names: "Cut v2" is newer than "Cut v1", and "Cut v1" is newer than "Cut".

## Keys

| Key | Action |
| --- | --- |
| 1 / 2 | No / yes, then the next clip. The same key again clears the answer. |
| ← / → | Back / skip |
| Space | Pause or play |
| M | Sound on or off |
| S | Preview speed: 1x, 1.5x, 2x |
| G | Overview of all clips |

## Clips that cannot play

A clip without a preview stays in its place, with a still frame as the large picture. You can still say yes or no to it or skip it. One line gives the reason:

- **The file is missing.** The clip plays by itself once its drive is connected again.
- **macOS blocks access, Blackmagic RAW is turned off, or Blackmagic RAW Player is missing.** The app has a button that leads to the fix. It checks again when you come back to its window, and the clip then plays by itself.
- **Anything else,** such as an MXF file in the app or a clip without a file of its own. If there is a file, the preview is tried twice before the line appears.

The terminal script tells only a missing file from the rest, because `ffmpeg` gives no other reasons. It prints the error of `ffmpeg` in the terminal.

## What "Create clean timeline" does

Your timeline is never changed. Decisions are saved as you give them, by the terminal script in `data/`, so you can stop and continue later.

The button works once you have rejected at least one clip:

1. It compares your timeline with what the page showed. If the timeline changed, it creates nothing, shows the new numbers and asks again.
2. It duplicates the timeline. Until the last check, the new one is called "<name> v1 (unfinished)".
3. It deletes the rejected clips from the duplicate and closes all gaps. Yes clips and skipped clips stay, in their original order. Clips you have not reached count as skipped.
4. It compares every clip that is left with the original. If anything differs, it deletes the new timeline and tells you.
5. It names the new timeline "<name> v1", or the next free version number. Running it on "<name> v1" makes "<name> v2".
6. It opens the new timeline in Resolve and in Rejectotron 3000. Yes answers carry over, so only the skipped clips are undecided.

If Resolve or Rejectotron 3000 stops during this, an unfinished timeline may stay in your project. It may still hold rejected clips. Rejectotron 3000 asks whether to delete it the next time it reads a timeline of that project. After "Keep it", it never asks about that one again. It saves the IDs of the timelines it makes and asks only about those. It does not ask about one that you renamed.

## Limits

- Only clips on the first video track are judged.
- Music, voice-over, titles, transitions and timeline markers are left out of the new timeline, because they would no longer line up.
- Gaps you left on purpose are closed too.
- The moving preview is made from the original file and has no grade. The frame strip comes from Resolve and has the grade.
- Previews take up to 5 GB, and the oldest are deleted first. The terminal script keeps them in `data/previews`. You can delete that folder at any time.

## Website

`website/` holds the one page for https://sajgal.github.io/rejectotron-3000. Open `website/index.html` to see it. It has no scripts and loads nothing from other addresses. `website/icon.svg` is a copy of `mac/icon.svg`.

**Add the pictures.** The page has two empty places. Both pictures are PNG files, 1424 pixels wide, which is twice the width of the column. The height can be any number.

| File | What it shows |
| --- | --- |
| `website/app-window.png` | The whole app window with a clip playing, without recognisable people, clients or project names |
| `website/open-anyway.png` | The Open Anyway button in System Settings > Privacy & Security, cut close around it so it is readable on a phone |

1. Press Command-Shift-4, then Space, and click the window with Option held down. Option leaves out the shadow. For the second picture, press only Command-Shift-4 and drag around the button.
2. Make each picture 1424 pixels wide. Replace `SCREENSHOT` with its file, and use `website/open-anyway.png` for the second one:

   ```bash
   sips -s format png --resampleWidth 1424 SCREENSHOT --out website/app-window.png
   ```

   This prints the heights:

   ```bash
   sips -g pixelHeight website/*.png
   ```

3. In `website/index.html`, replace each `<div class="shot ...">` with the `<img>` line from the comment above it. Write the height in place of `HEIGHT`, and delete the comment.
4. Commit the pictures and the page, and bring them to `main` on GitHub. The workflow below publishes what is there, not what is on your Mac.

**Publish.** `.github/workflows/publish-website.yml` publishes `website/` and nothing else. It starts only by hand, never after a push. GitHub's free plan needs a public repository for this.

1. Do this once. On GitHub, open Settings > Pages and set Source to "GitHub Actions". Do not choose "Deploy from a branch", because that can publish `docs/`.
2. Open Actions > Publish website, click "Run workflow" and choose `main`. GitHub shows the workflow there once it is on `main`.
3. After each release, run it again, so the download button names the new version.

## Tests

`python3 test_all.py` runs every test file except `test_resolve.py`, in parts at the same time. It finds new test files and cases by itself. If a part fails, it prints the names of the failed cases at the end, and the path of a temporary file with the output. It also fails if it ran fewer or more cases than the files have. You can also run each file alone.

`python3 test_server.py` starts the server as the app and as the terminal script, and sends it requests. It also edits the timeline of a stand-in for Resolve and checks that decisions and previews do not wait while that is read, and that still frames wait only briefly. It takes functions away from the stand-in and checks that the app hears of it, and it checks that the list of functions in `resolve_ops.py` has every one that the code uses. It also compiles the preview program and tries it on generated films, and it compiles and tries the part of the app that chooses the message for the state of Resolve. It does not need Resolve or ffmpeg.

`python3 test_project_switch.py` checks when `test_resolve.py` may switch projects and that it finds the way back. It does not need Resolve.

`python3 test_page.py` loads the page in the app's own web view, with `Page.swift`, `Screen.swift`, `Quitting.swift`, the two files that run Python and a stand-in for Resolve. It checks that the page returns to the right clip after a message and after it loads again. It edits and deletes the timeline and changes the project, and checks that the page follows. It also makes previews fail, checks the line and button on the clip, and checks that the clip plays once the cause is gone. It quits the app during a creation and checks that the app waits, and that it stays open after a failure. It also lets the app start Python itself, ends that process at different moments, and checks what comes back. You see no window, and it does not need Resolve.

`python3 test_build.py` builds the public app and its disk image from a copy of the code, so `build/` stays as it is. It checks that no build leaves a disk image attached. It opens the image, copies the app out and checks the signature, the bundle identifier, the version, the icon sizes, that the app has its licence texts, and that the program has the notice for the About window. It also checks that Sparkle is unchanged, that the appcast is signed, and that a build without a key, with a wrong key or with a wrong archive of Sparkle stops. It signs with a key that it makes itself. It needs `rsvg-convert` and a macOS with `diskutil image attach`. It does not start the app and does not need Resolve.

`python3 test_update.py` builds two test versions and lets Sparkle update the first one from an address on this Mac. It checks that the update installs with a valid signature, and that three updates with a wrong signature are refused. You see no window. It does not start the app and does not need Resolve.

`python3 test_help.py` checks that the Help menu has its two items, and it checks their addresses with the four versions. It does not click the items. It also checks `LICENSE` and the beginning of this file, and that the form in `.github/ISSUE_TEMPLATE/` has a field for each version. It opens no browser and does not need Resolve. GitHub reads the form only from `main`, so look at it there after a change.

`python3 test_website.py` checks that the website loads nothing from another address, that its files exist, and that the download button has the version from `mac/Info.plist`. It also checks that the workflow starts only by hand and publishes only `website/`. It does not need Resolve or internet.

### After a Resolve update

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

### Try a Resolve function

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

### Try the app by hand

With Resolve open, run:

```bash
python3 test_resolve.py --hold
```

It opens the test project with two timelines of generated clips, "Rejectotron check example" and "Rejectotron check second". Control-C deletes every timeline in the test project, also the clean timelines you made there, and opens your previous project again. Keep the test project open until then.

`--hold --clips 500` opens one timeline of 500 clips instead, "Rejectotron check long". Creating a clean timeline from it takes several seconds, long enough to quit Resolve or the app meanwhile. If you quit Resolve, open it again before you press Control-C. The script then connects again, deletes the test timelines and opens your project. It does not switch away from a project that is not safe to leave. If Resolve is still closed, the next run deletes the test timelines.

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

To see the screen for a missing function, copy the built app, add a name that does not exist to `REQUIRED_FUNCTIONS` in `Contents/Resources/app/resolve_ops.py` of the copy, and sign the copy again with `codesign --force --sign - --entitlements mac/entitlements.plist --options runtime`. "Check for Updates" is gray in a test build without an update address.

The entry `try-page` in `.claude/launch.json` runs the terminal script on port 8766 from a copy in `build/try`. The copy has its own `data/` folder, so your decisions stay as they are.

An agent that uses computer-use needs full-screen control to open the timeline menu in the app. To see the video, run `open` on the app right before each capture, because it is black behind other windows. Click the buttons by coordinate.

## Licence

Rejectotron 3000 has the [MIT licence](LICENSE). The app also contains [Sparkle](https://sparkle-project.org), which has its own. The licence texts of both are in the app, in `Contents/Resources/Licences`.
