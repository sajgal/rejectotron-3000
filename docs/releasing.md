# Release a new version

The repository is public. Everything you push, and every release, is readable at once. The signing key has to exist already: README.md, "Updates", says how to make it.

## Choose the version

Versions follow [semantic versioning](https://semver.org) and always have three numbers, such as `1.0.0`. The tag is the version with a `v` in front. Raise the first number if users have to change something or lose something, the second for new features, and the third if there are only fixes.

## Prepare

1. Set the version in three places: `CFBundleShortVersionString` and `CFBundleVersion` in `mac/Info.plist`, and the download button in `website/index.html`. `test_website.py` and `test_build.py` check it.
2. If the window of the app looks different from `website/app-window.png`, ask Matej for a new screenshot. README.md, "Replace the pictures", says how to put it on the website.
3. Write the release notes in `build/NOTES.md`, which git ignores. Start from the notes of the last release, which `gh release view --json body --jq .body` prints. Put the changes for users under "New since" and the last version, and correct the limits that changed.
4. Run `python3 test_all.py`, and `python3 test_resolve.py` when Resolve is free.
5. Commit everything on a branch, open a pull request, and wait until it is merged. Then update your `main` and build from it.

## Build

```bash
mac/build.sh --release
```

This makes `Rejectotron-3000.dmg` and the signed `appcast.xml` in `build/release`. macOS asks whether `sign_update` may use the key. The build stops if a file of the app is not committed. The app has the ID of the commit in its `Info.plist`, as `SourceCommit`.

Quit the installed app and try the new one from `build/release`. Keep the older version in Applications, because the last step of "Publish" updates it:

```bash
open "build/release/Rejectotron 3000.app"
```

If you change a file of the app after that, build again.

## Publish

Both files belong in the same release, unchanged. The app refuses a disk image that does not fit the appcast. Replace `1.0.0` with the version.

1. Make a draft. Only people with write access see it. Take the commit from the app, so the tag names the right code:

   ```bash
   gh release create v1.0.0 build/release/Rejectotron-3000.dmg build/release/appcast.xml --draft --target "$(plutil -extract SourceCommit raw 'build/release/Rejectotron 3000.app/Contents/Info.plist')" --title "Rejectotron 3000 1.0.0" --notes-file build/NOTES.md
   ```

2. Publish it. It must be the latest release and not a pre-release, because the download button and the update check use the latest one:

   ```bash
   gh release edit v1.0.0 --draft=false --prerelease=false --latest
   ```

3. Compare the public files with yours. Both commands print nothing if they are the same:

   ```bash
   curl -sL https://github.com/sajgal/rejectotron-3000/releases/latest/download/Rejectotron-3000.dmg | cmp - build/release/Rejectotron-3000.dmg
   ```

   ```bash
   curl -sL https://github.com/sajgal/rejectotron-3000/releases/latest/download/appcast.xml | cmp - build/release/appcast.xml
   ```

4. Publish the website, so the button names the new version:

   ```bash
   gh workflow run publish-website.yml --ref main
   ```

5. Once the workflow has finished, look at https://sajgal.github.io/rejectotron-3000. The button has to name the new version, and the pictures have to be the new ones.

6. Quit the new app, open the older version in Applications and choose "Check for Updates". It has to find the new one and install it.

If something is wrong after somebody has downloaded it, publish a new version. Do not change the files of a release.
