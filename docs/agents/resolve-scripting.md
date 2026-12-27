# What Resolve's scripting does

These facts are missing from Blackmagic's documentation or differ from it. They were seen in DaVinci Resolve Studio 21.2.2. The documentation is in `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting`: `README.md` and `DaVinciResolveScript.pyi`.

`test_resolve.py` has working code for most of this. Use its functions, such as `reason_to_stay`, `Previous` and `Bench`, before you write your own.

## Functions

- A function that does not exist gives `None`, and `hasattr` still says `True`. Look for the name in `dir(object)`, as `missing_functions` in `resolve_ops.py` does.
- Add every Resolve function that the code starts to use to `REQUIRED_FUNCTIONS` in `resolve_ops.py`. A check in `test_resolve.py` fails if a name is missing. It compares names only, so make sure yourself that the name is under the right kind of object.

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

## Media and timelines

- `DuplicateTimeline` gives `None` and `SetName` gives `False` if another timeline has that name. `SetName` keeps the ID.
- `DuplicateTimeline` opens the new timeline.
- `DeleteTimelines` can delete the open timeline. Resolve then opens another one, not always the one that was open before.
- `DeleteClips` with only the video item leaves its linked audio on the timeline.
- `ImportMedia` returned `None` for `[{"FilePath": path}]`. A list of paths works.
- `ExportThumbnails` still succeeds if the original file is missing. Some or all of the pictures then say "Media Offline". They were right again at once when the file was back.
- `ExportThumbnails` fails for the whole sheet if the file is damaged.
- While a project with a film is open, macOS may refuse to eject the drive of that film because it is in use.
- `SetSpeed` with 200 percent halves the length of a clip that was just placed on the timeline.
- Appending a clip over another one replaces the part that it covers.
- Resolve imports the uncompressed QuickTime film that `write_film` makes, so tests need no ffmpeg.
