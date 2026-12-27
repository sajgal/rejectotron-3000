## Agent skills

### Issue tracker

Maps, tickets and specs are GitHub issues in `sajgal/rejectotron-3000`, not local files. See `docs/agents/issue-tracker.md`.

### Tests

- `test_server.py` covers the Python process and its HTTP requests. It needs no Resolve.
- `test_resolve.py` covers everything that talks to Resolve. It switches projects, so ask Matej whether Resolve is free before you run it.

Matej agreed to this split, so the `tdd` skill does not need to ask about it again.
