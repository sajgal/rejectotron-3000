# How can a free Mac app be distributed and updated?

Type: research
Label: wayfinder:research
Status: resolved

## Question

Which routes work for a free app that starts a program inside another app: direct download, GitHub Releases, Homebrew cask, Mac App Store? For each: cost, signing and notarization needs, and what a user sees on first launch with and without notarization on current macOS. Include how updates reach users, such as Sparkle or a manual download, and whether signing and notarizing work with only the Command Line Tools installed.

## Answer

The research recommends a disk image on GitHub Releases, signed with Developer ID and notarized, with Sparkle for updates.

- The Apple Developer Program costs 99 USD a year. Individuals cannot get the fee waiver.
- Notarized: the user confirms once on first launch. Not notarized: macOS blocks the app until the user clicks Open Anyway in System Settings and enters a password.
- A Homebrew cask is an optional extra. The Mac App Store does not fit, because its sandbox conflicts with running Resolve's Python. That conflict is inferred from the rules.
- The Command Line Tools contain the signing and notarizing tools.

Untested: a real signing and notarizing run, the first-launch dialogs on macOS 27, and building with Sparkle without Xcode.

Findings and sources: `docs/research/distribution.md` on branch `research/distribution` (commit 0820fa7). Read it with `git show research/distribution:docs/research/distribution.md`.
