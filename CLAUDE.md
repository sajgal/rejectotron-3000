## Agent skills

### Issue tracker

Maps, tickets and specs are GitHub issues in `sajgal/rejectotron-3000`, not local files. See `docs/agents/issue-tracker.md`.

The repository is public, with its history and the earlier edits of issues. In commits, issues and comments, describe footage, projects, people, drives and folders by kind, such as "a Panasonic clip on an external drive".

### Glossary

Read `GLOSSARY.md` before you name anything in code, tests, docs, issues or commits.

### Branches

Start new work on a new branch from an updated `main`. When it is done, push the branch and open a pull request. Features from one session may share a branch and a pull request. Matej merges it himself when he wants to.

### Resolve scripting

Read `docs/agents/resolve-scripting.md` before you call a Resolve function that the code does not use yet, or switch projects.

### Releases

Read `docs/releasing.md` before you build or publish a release.

### Tests

Read `docs/testing.md` before you change how the page looks or plays, run `test_resolve.py`, try the app by hand, or add a test file.

- `test_server.py` covers the Python process, its HTTP requests, the Swift preview program and `ResolveCheck.swift`, which chooses the screen for the state of Resolve. It needs no Resolve.
- `test_page.py` covers what `index.html`, `Page.swift`, `Screen.swift`, `Quitting.swift`, `PythonKeeper.swift` and `PythonServer.swift` do together, in a web view outside the screen. It needs no Resolve.
- `test_project_switch.py` covers when `test_resolve.py` may switch projects and how it finds the way back. It needs no Resolve.
- `test_build.py` covers `build.sh`: the disk image, the app in it and the signed `appcast.xml`. It needs no Resolve.
- `test_update.py` covers an update through Sparkle from an address on this Mac, and updates with a wrong signature. It needs no Resolve.
- `test_help.py` covers the items and addresses of the Help menu, the form in `.github/ISSUE_TEMPLATE/`, `LICENSE` and the beginning of the README. It needs no Resolve.
- `test_website.py` covers `website/` and the workflow that publishes it. It needs no Resolve.
- `test_private.py` covers paths of a Mac, drive names and email addresses in the files that git publishes. It needs no Resolve.
- `test_resolve.py` covers everything that talks to Resolve. It switches projects, so ask Matej whether Resolve is free before you run it.
- `test_all.py` runs all of these except `test_resolve.py`, in parts at the same time. Use it for a full run.

Matej agreed to this split, so the `tdd` skill does not need to ask about it again.
