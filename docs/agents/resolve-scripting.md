# What Resolve's scripting does

These facts are missing from Blackmagic's documentation or differ from it. They were seen in DaVinci Resolve Studio 21.2.2. The documentation is in `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting`: `README.md` and `DaVinciResolveScript.pyi`.

`test_resolve.py` has working code for most of this. Use its functions, such as `reason_to_stay`, `Previous` and `Bench`, before you write your own.

## Functions

- A function that does not exist gives `None`, and `hasattr` still says `True`. Look for the name in `dir(object)`, as `missing_functions` in `resolve_ops.py` does.
- Add every Resolve function that the code starts to use to `REQUIRED_FUNCTIONS` in `resolve_ops.py`. A check in `test_resolve.py` fails if a name is missing. It compares names only, so make sure yourself that the name is under the right kind of object.

## Switching projects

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

## Media and timelines

- `ImportMedia` returned `None` for `[{"FilePath": path}]`. A list of paths works.
- `SetSpeed` with 200 percent halves the length of a clip that was just placed on the timeline.
- Appending a clip over another one replaces the part that it covers.
- Resolve imports the uncompressed QuickTime film that `write_film` makes, so tests need no ffmpeg.
