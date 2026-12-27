# Select tool

Go through the clips of a DaVinci Resolve timeline, answer yes or no to each, then create a new timeline without the rejected ones.

## Start

Open your project in Resolve, then run:

```bash
python3 select_tool.py
```

The page opens at http://localhost:8765 with the timeline you have open. You can pick another one at the top left. Press Control-C in the terminal to stop.

It needs Resolve Studio with Preferences > System > General > External scripting set to Local, and `ffmpeg`.

If the timeline has a newer version, the tool warns you when you open it and offers to open the newest one. A yellow bar stays at the top while you work on the older version. The tool goes by the names: "Cut v2" is newer than "Cut v1", and "Cut v1" is newer than "Cut".

## Keys

| Key | Action |
| --- | --- |
| 1 / 2 | No / yes, then the next clip. The same key again clears the answer. |
| ← / → | Back / skip |
| Space | Pause or play |
| M | Sound on or off |
| S | Preview speed: 1x, 1.5x, 2x |
| G | Overview of all clips |

## What "Create clean timeline" does

Your timeline is never changed. Answers are saved in `data/` as you give them, so you can stop and continue later.

The button works once you have rejected at least one clip:

1. It duplicates the timeline as "<name> v1", or the next free version number. Running it on "<name> v1" makes "<name> v2".
2. It deletes the rejected clips from the duplicate and closes all gaps. Yes clips and skipped clips stay, in their original order. Clips you have not reached count as skipped.
3. It compares every clip that is left with the original. If anything differs, it deletes the new timeline and tells you.
4. It opens the new timeline in Resolve and in the tool. Yes answers carry over, so only the skipped clips are undecided.

## Limits

- Only clips on the first video track are judged.
- Music, voice-over, titles, transitions and timeline markers are left out of the new timeline, because they would no longer line up.
- Gaps you left on purpose are closed too.
- The moving preview is made from the original file and has no grade. The frame strip comes from Resolve and has the grade.
- Previews are kept in `data/previews`, up to 5 GB. You can delete that folder at any time.

## Test after a Resolve update

With Resolve open, run:

```bash
python3 test_resolve.py
```

It makes its own project, "Rejectotron 3000 test", with generated clips. It tries the code there, creates a clean timeline, prints how long that took, and exits with an error if a check fails. Afterwards your project and timeline are open again. Do not use Resolve while it runs.

It switches projects only when that is safe. It stops without changing anything if:

- a render is running
- Live Save is off
- other people can work in the open project
- the open project has content but was never saved
- the open project is in a folder that the Project Manager does not show

If the open project is empty and was never saved, Resolve does not keep it. The script then opens a new empty one with the same name.

`--only TEXT` runs the checks with that text in their title. `--clips 500` only measures a clean timeline from 500 clips.
