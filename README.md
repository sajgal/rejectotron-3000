# Rejectotron 3000

Pick or reject each clip on your DaVinci Resolve timeline. Then create a new timeline without the rejected ones.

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

The icon is `mac/icon.svg`. The 16 pixel size has its own drawing, `mac/icon-16.svg`, because the X and the check mark are not readable when the large one is made that small.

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

**Release a version.** [docs/releasing.md](docs/releasing.md) says how to build and publish one.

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
| Q / W | Reject / pick, then the next clip. The same key again clears the answer. |
| ← / → | Back / skip |
| Space | Pause or play |
| E | Jump ahead by 15% of the clip's length, or to its end if less is left |
| M | Sound on or off |
| S | Preview speed: 1x, 1.5x, 2x |
| L | LUT on or off, for log footage |
| G | Overview of all clips |

## Log footage

The LUT button shows log footage with normal contrast and colour. It is one general curve from log to Rec. 709. It starts from Panasonic V-Log, so other kinds of log look less exact. Clips that are not log get too much contrast, so turn it off for those.

The LUT changes only the video on screen, while it plays. The previews, your footage and the timelines in Resolve stay as they are. The still frames come from Resolve with your grade and never get the LUT. The LUT is off at first. After that it stays as you left it, also after you quit.

## Clips that cannot play

While a preview is being made, the video area shows a spinner.

A clip without a preview stays in its place, with a still frame as the large picture. You can still pick, reject or skip it. One line gives the reason:

- **The file is missing.** The clip plays by itself once its drive is connected again.
- **macOS blocks access, Blackmagic RAW is turned off, or Blackmagic RAW Player is missing.** The app has a button that leads to the fix. It checks again when you come back to its window, and the clip then plays by itself.
- **Anything else,** such as an MXF file in the app or a clip without a file of its own. If there is a file, the preview is tried twice before the line appears.

The terminal script tells only a missing file from the rest, because `ffmpeg` gives no other reasons. It prints the error of `ffmpeg` in the terminal.

## What "Create clean timeline" does

Your timeline is never changed. Decisions are saved as you give them, by the terminal script in `data/`, so you can stop and continue later.

The button works once you have rejected at least one clip:

1. It compares your timeline with what the page showed. If the timeline changed, it creates nothing, shows the new numbers and asks again.
2. It duplicates the timeline. Until the last check, the new one is called "<name> v1 (unfinished)".
3. It deletes the rejected clips from the duplicate and closes all gaps. Picked and skipped clips stay, in their original order. Clips you have not reached count as skipped.
4. It compares every clip that is left with the original. If anything differs, it deletes the new timeline and tells you.
5. It names the new timeline "<name> v1", or the next free version number. Running it on "<name> v1" makes "<name> v2".
6. It opens the new timeline in Resolve and in Rejectotron 3000. Your picked clips carry over, so only the skipped clips are undecided.

If Resolve or Rejectotron 3000 stops during this, an unfinished timeline may stay in your project. It may still hold rejected clips. Rejectotron 3000 asks whether to delete it when it next shows a timeline of that project, or as soon as Resolve has made the unfinished one. After "Keep it", it never asks about that one again. It saves the ID of each timeline it makes and asks only about those. Until Resolve has made the timeline, it saves the name instead, and forgets it if there is no such timeline after 10 minutes. It does not ask about one that you renamed.

## Limits

- Only clips on the first video track are judged. Clips on other video tracks are left out of the new timeline.
- Music, voice-over, titles, transitions and timeline markers are left out of the new timeline, because they would no longer line up.
- Gaps you left on purpose are closed too.
- The moving preview is made from the original file and has no grade. The frame strip comes from Resolve and has the grade.
- Previews take up to 5 GB, and the oldest are deleted first. The terminal script keeps them in `data/previews`. You can delete that folder at any time.

## Website

`website/` holds the one page for https://sajgal.github.io/rejectotron-3000. Open `website/index.html` to see it. It has no scripts and loads nothing from other addresses. `website/icon.svg` is a copy of `mac/icon.svg`.

**Replace the pictures.** The page has two PNG files. Its column is 712 points wide, so 1424 pixels are enough.

| File | What it shows |
| --- | --- |
| `website/app-window.png` | The whole app window with a clip playing, 1424 pixels wide. It shows no client. |
| `website/open-anyway.png` | The Security part of System Settings > Privacy & Security, with a red frame around Open Anyway. It is cut close, so it is readable on a phone. |

1. Press Command-Shift-4, then Space, and click the window with Option held down. Option leaves out the shadow. For the second picture, press only Command-Shift-4 and drag around the Security part.
2. Replace `SCREENSHOT` with the file of the app window:

   ```bash
   sips -s format png --resampleWidth 1424 SCREENSHOT --out website/app-window.png
   ```

3. This prints the sizes. Write them in the two `<img>` lines of `website/index.html`:

   ```bash
   sips -g pixelWidth -g pixelHeight website/*.png
   ```

4. Commit the pictures and the page, and bring them to `main` on GitHub. The workflow below publishes what is there, not what is on your Mac.

**Publish.** `.github/workflows/publish-website.yml` publishes `website/` and nothing else. It starts only by hand, never after a push. GitHub's free plan needs a public repository for this.

1. Do this once. On GitHub, open Settings > Pages and set Source to "GitHub Actions". Do not choose "Deploy from a branch", because that can publish `docs/`.
2. Open Actions > Publish website, click "Run workflow" and choose `main`. GitHub shows the workflow there once it is on `main`.

## Tests

[docs/testing.md](docs/testing.md) says how to run the tests, and how to try the app by hand.

## Licence

Rejectotron 3000 has the [MIT licence](LICENSE). The app also contains [Sparkle](https://sparkle-project.org), which has its own. The licence texts of both are in the app, in `Contents/Resources/Licences`.
