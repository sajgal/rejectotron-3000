# What Resolve's scripting does

These facts are missing from Blackmagic's documentation or differ from it. They were seen in DaVinci Resolve Studio 21.2.2. The documentation is in `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting`: `README.md` and `DaVinciResolveScript.pyi`.

`test_resolve.py` has working code for most of this. Use its functions, such as `reason_to_stay`, `Previous` and `Bench`, before you write your own.

To try something, write a file and run it with `python3 test_resolve.py --try FILE`. `docs/testing.md` says what the file can use. Matej has to agree before you use Resolve. Try a function that the code does not use yet in a run of its own. The script says if Resolve stopped answering during that run, and then only the lines printed before that count.

## Functions

- A function that does not exist gives `None`, and `hasattr` still says `True`. Look for the name in `dir(object)`, as `missing_functions` in `resolve_ops.py` does. `dir()` of `None` has no name that starts with a capital letter. `dir()` takes 3 to 11 milliseconds for each object.
- Add every Resolve function that the code starts to use to `REQUIRED_FUNCTIONS` in `resolve_ops.py`. The app shows "does not work with Resolve ... yet" if Resolve lacks one of them. A case in `test_server.py` fails if a name is missing. It compares names only, so make sure yourself that the name is under the right kind of object.

## Switching projects

- Matej's yes covers the projects that you named in the question. Ask again before you create or open another one.
- With Live Save on, each change was on disk at once.
- With Live Save off, `LoadProject` writes the unsaved changes of the open project to disk without asking.
- No function tells whether Live Save is on. `IsProjectLiveSaveEnabled` in `~/Library/Preferences/Blackmagic Design/DaVinci Resolve/config.user.xml` does. Resolve updates the file as soon as the preferences are saved. `IsLiveSaveEnabled` in the same file is something else.
- An empty project that was never saved is gone after a switch.
- `LoadProject` finds only projects in the open folder of the Project Manager. That folder was once back at the top after a run, so open it again before you load.
- `LoadProject` can return the wrong project if two loaded projects have the same name, even in different folders. Compare `GetUniqueId()`.
- `LoadProject` returned `None` for a project that is not in the open folder. The documentation says that it raises. Expect both.
- A loaded project stays in memory. `CloseProject` it after you switch away, then `DeleteProject` works.
- A project keeps its open timeline when you switch away and back.
- After a switch, the object of the old project answers `None` to every call, also when that project is open again. Ask for a new one.
- 2,500 reads during switches by script never showed a mix of two projects. A new project has no open timeline and a timeline count of 0.
- `GetProjectLastModifiedTime` returned `None`. `GetProjectAttributesInCurrentFolder` has the date.

## When Resolve stops

This was tested with a creation from 500 clips.

- If Resolve quits or crashes during a call, the call ends with a `TypeError` that says `'NoneType' object is not callable`. It did not hang. Every later call on an old object fails the same way, also when Resolve runs again.
- After that, `scriptapp("Resolve")` returns `None` at once until Resolve runs again.
- A running script did not delay a quit through AppleScript, although `osascript` printed "User cancelled".
- With Live Save on, a new timeline was still there after a quit and after a force quit, with the same ID.
- A force quit lost the last changes. The rejected clips that were deleted about 0.1 seconds earlier were back. In another try, a `SetName` just before the force quit was kept.
- After a force quit, wait 2 seconds before `open`. Without the wait, it once failed with error -600. Resolve accepted connections 7 to 8 seconds after `open`.
- After a restart, Resolve opened a new "Untitled Project" and not the last project. `clean_up` in `test_resolve.py` connects again and opens the test project.
- For about 5 seconds before the process ends, a quitting Resolve reports an empty "Untitled Project" and then accepts no connection.

## Connecting

- `resolve_ops.connect` calls `scriptapp("Resolve")` for each request. One Python process can reach Resolve again this way after a restart.
- "External scripting using" works at once, without a restart of Resolve. With None, `scriptapp` returns `None`, the same as for a closed Resolve.

## Clip IDs after an edit

- A clip keeps its ID when it is trimmed, moved or given another speed.
- After a split, the left part keeps the ID and the right part gets a new one. This is the same for Timeline > Split Clips and for a split that comes from moving another clip over the middle.
- Undo brings back the ID of a clip that was deleted. Undo of a split joins the clip under its old ID, and redo gives the right part the same new ID again.
- `SetSpeed` changes the source range. With 50 percent, a clip kept its length and used half of its source frames. With 200 percent, a clip with free frames after it used more of them, up to the end of its film.
- In the middle of an edit or an undo, a clip can have a position but `None` for `GetSourceStartFrame` and `GetSourceEndFrame`. A deleted item answers `None` to every call and raises nothing. `resolve_ops.py` raises `HalfEdited` then, and the next check of the app reads again.
- An empty track gives an empty list. `None` means that the timeline was deleted or that there is no such track. A deleted timeline answers `None` to every call.
- No function splits a clip or calls undo. `MoveItems` over the middle of another clip splits that one. For undo, press Edit > Undo with computer-use, which works while Resolve is in the background.
- Timeline > Split Clips changed nothing while another clip was selected. Press Edit > Deselect All first.
- `AppendToTimeline` with 6 frames over the middle of a longer clip returned an item but changed nothing on that track.
- Resolve was gone shortly after a call to `DetectSceneCuts` on generated clips. The call returned `True`, and the next calls returned `None`. macOS wrote no crash report. Do not use it in tests.

## How long calls take

- A call on an item takes about 0.1 milliseconds, so one function for 500 clips takes about 0.06 seconds. `GetClipProperty` takes 0.35 to 0.6 seconds for 500 clips.
- One thread at a time uses Resolve, behind `ops.LOCK`. `in_turns` in `select_tool.py` releases the lock after every 20 clips. With 500 clips, the 2 second check takes about 0.5 seconds, and still frames then wait no longer than without it.

## Media and timelines

- `DuplicateTimeline` gives `None` and `SetName` gives `False` if another timeline has that name. `SetName` keeps the ID.
- `DuplicateTimeline` opens the new timeline.
- If Python is killed during `DuplicateTimeline`, Resolve still finishes the new timeline. Its ID is lost with that Python, but another process can find the timeline by its name. With 500 clips, a new Python found it within 3 seconds.
- `DeleteTimelines` can delete the open timeline. Resolve then opens another one, not always the one that was open before.
- Edit > Undo brings a deleted timeline back with its ID, also after `DeleteTimelines`. If no other timeline was open, Resolve opened it again.
- `DeleteClips` with only the video item leaves its linked audio on the timeline.
- `ImportMedia` returned `None` for `[{"FilePath": path}]`. A list of paths works.
- `ExportThumbnails` still succeeds if the original file is missing. Some or all of the pictures then say "Media Offline". They were right again at once when the file was back.
- `ExportThumbnails` fails for the whole sheet if the file is damaged.
- While a project with a film is open, macOS may refuse to eject the drive of that film because it is in use.
- `SetSpeed` with 200 percent halves the length of a clip that was just placed on the timeline.
- Appending a clip over another one replaces the part that it covers.
- Resolve imports the uncompressed QuickTime film that `write_film` makes, so tests need no ffmpeg.
