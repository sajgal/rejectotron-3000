# How to distribute and update Savinci

Checked on 2026-12-27, on macOS 27.2.1 with the Command Line Tools and no signing identity.

Each finding carries one of these labels:

- Documented: the linked page says it.
- Checked locally: a command on this Mac showed it.
- Inferred: a conclusion from the facts beside it. Nobody has tested it.

## Short answer

1. Publish a disk image on GitHub Releases, signed with a Developer ID certificate, notarized and stapled. The website can link straight to it. Hosting is free. Signing needs the Apple Developer Program at 99 USD a year.
2. Without notarization, macOS blocks the first launch. The user must open System Settings, click Open Anyway and enter a password. The old Control-click shortcut has been gone since macOS Sequoia.
3. Use Sparkle for updates. Its feed and downloads can sit on GitHub too. A manual download is the fallback.
4. A Homebrew cask is an optional extra. The official one needs notarization and public interest. A personal tap has no such entry test. The Mac App Store does not fit how Savinci works.
5. The Command Line Tools include everything needed to sign, notarize and staple. Only the tools' presence is checked. A real submission is untested because there is no developer account.

## Routes compared

| Route | Cost | Signing and notarization | First launch | Updates | Fits Savinci |
| --- | --- | --- | --- | --- | --- |
| Direct download from a website | 99 USD a year for signing, plus any hosting | Developer ID and notarization, to avoid the block | Notarized: one confirmation. Otherwise: blocked until Open Anyway | Sparkle or manual download | Yes |
| GitHub Releases | 99 USD a year for signing. Hosting is free | Same as direct download | Same as direct download | Sparkle or manual download | Yes, recommended |
| Official Homebrew cask | No Homebrew fee found. 99 USD a year for signing | Must pass Gatekeeper, so notarization is needed in practice | Same Gatekeeper check, because Homebrew quarantines cask downloads | `brew upgrade`, or Sparkle with `auto_updates true` | Later, once the project is known |
| Personal Homebrew tap | No Homebrew fee found. 99 USD a year if signed | The official cask rules do not apply. Gatekeeper still does | Same as the official cask | Same as the official cask | Optional |
| Mac App Store | 99 USD a year | App Store signing, App Sandbox and App Review. No separate notarization | No Gatekeeper override needed (inferred) | App Store | No |

The 99 USD is one membership that covers every row, not a fee per route. An unsigned release costs nothing, but its users get the blocked first launch.

## Findings

### Cost

- Documented: the Apple Developer Program costs 99 USD per membership year. Local prices may vary. [Apple enrollment](https://developer.apple.com/programs/enroll/)
- Documented: the fee waiver is for nonprofits, accredited schools and government bodies. Individuals, sole proprietors and single-person businesses cannot get it. A free app does not qualify by being free. [Apple fee waiver](https://developer.apple.com/support/fee-waiver/)
- Documented: only the Account Holder can create a Developer ID certificate, apart from cloud-managed certificates. [Apple Developer ID certificates](https://developer.apple.com/help/account/certificates/create-developer-id-certificates/)
- Documented: if the membership ends, people can still download, install and run apps already signed with Developer ID. Once the certificate expires, new certificates for updates require membership again. [Apple Developer ID support](https://developer.apple.com/support/developer-id/)
- Documented: GitHub allows files under 2 GiB each, up to 1,000 files per release, with no limit on release size or bandwidth. [GitHub releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)

### What the user sees on first launch

With Developer ID and notarization:

- Documented: macOS asks once whether the user is sure they want to open the downloaded app. [Apple: Safely open apps](https://support.apple.com/en-us/102445)
- Documented: stapling attaches the notarization ticket to the app or disk image. Gatekeeper then finds it without a network connection. Without stapling, Gatekeeper may block the app on an offline Mac. [Apple notarization workflow](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow), [Apple packaging guide](https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution)

Without notarization:

- Documented: macOS shows an alert that it cannot verify the developer or check the app for malicious software. To continue, the user does this:
  1. Try to open the app and dismiss the alert.
  2. Open System Settings, then Privacy & Security, and scroll to Security.
  3. Click Open Anyway. The button is there for about an hour after the attempt.
  4. Confirm again and enter the login password.

  macOS then remembers the exception for that app. [Apple: unknown developer](https://support.apple.com/guide/mac-help/open-a-mac-app-from-an-unknown-developer-mh40616/mac), [Apple: Safely open apps](https://support.apple.com/en-us/102445)
- Documented: Control-click no longer bypasses this, starting with macOS Sequoia. [Apple news, August 2024](https://developer.apple.com/news/?id=saqachfa)
- Documented: Developer ID alone is not enough. Software built after June 1, 2019 and distributed with Developer ID must also be notarized on macOS 10.15 and later. [Apple notarization](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)
- Documented: a managed Mac may not offer these settings at all. [Apple: Safely open apps](https://support.apple.com/en-us/102445)
- Checked locally: a small test app with an ad hoc signature and a quarantine mark was rejected by `spctl`. `syspolicy_check distribution` also failed it for the missing ticket. The app was not opened, so the dialogs were not seen.

The macOS 27 release notes mention Gatekeeper only for a new `spctl` cleanup command. [macOS 27 release notes](https://developer.apple.com/documentation/macos-release-notes/macos-27-release-notes) The support pages above do not name macOS 27. The exact wording of its dialogs needs a test.

### Signing and notarizing with only the Command Line Tools

It should work. Every tool is present, but the full path is untested.

- Documented: Apple says installing the Command Line Tools gives the same `notarytool` as Xcode. [TN3147](https://developer.apple.com/documentation/technotes/tn3147-migrating-to-the-latest-notarization-tool)
- Documented: `xcodebuild` ships only with Xcode. [Apple Command Line Tools](https://developer.apple.com/documentation/xcode/installing-the-command-line-tools) Apple documents manual signing with `codesign` for products built another way. [Apple distribution signing](https://developer.apple.com/documentation/xcode/creating-distribution-signed-code-for-the-mac)
- Checked locally: `notarytool` 1.1.4, `stapler`, `codesign`, `swiftc`, `ditto`, `hdiutil` and `syspolicy_check` exist. `notarytool` starts and asks for credentials. `stapler validate` runs. `swiftc` built the test app, `codesign` signed it ad hoc with the hardened runtime, and `hdiutil` made a disk image from it.
- Checked locally: `hdiutil create` prints a deprecation warning on this macOS and points to `diskutil image create from`. Apple's packaging guide still shows `hdiutil`.
- Checked locally: Keychain Access is present. Apple's steps for a certificate request use it, so creating the certificate does not need Xcode. [Apple certificate request](https://developer.apple.com/help/account/certificates/create-a-certificate-signing-request/)

The release steps, from the Apple pages above:

1. Build the app with `swiftc` or Swift Package Manager and assemble the bundle.
2. Sign nested code first, then the app. Use the Developer ID Application identity with `--timestamp` and `-o runtime`.
3. Create the disk image and sign it with `--timestamp`.
4. Run `xcrun notarytool submit <file> --keychain-profile <name> --wait`. Apple says this usually takes less than an hour.
5. Read the log, even after a success.
6. Run `xcrun stapler staple <file>`.
7. Test the downloaded file on another Mac.

`notarytool` accepts an app-specific password or an App Store Connect API key. A zip file can be notarized but not stapled. For a zip, staple the app and then zip it again.

### What Savinci's design changes

- Documented: Apple treats Python scripts as resources, because a script cannot hold a code signature. [Apple bundle layout](https://developer.apple.com/documentation/bundleresources/placing-content-in-a-bundle) The Python files belong in `Contents/Resources`, where the app's signature covers them.
- Checked locally: adding a `__pycache__` file inside the signed test app broke its signature check. `select_tool.py` also keeps its `data/` folder beside itself. The build must store answers and previews outside the app, and stop Python from writing cache files into it. `PYTHONDONTWRITEBYTECODE=1` or `-B` does the second.
- Documented: an app opened from where it was downloaded may run from a random path on its first launch. [Apple packaging guide](https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution) A disk image with an Applications shortcut encourages people to move it first.
- Documented: the hardened runtime needs an entitlement before an app may ask to send Apple events to other apps. [Apple events entitlement](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.automation.apple-events) Savinci needs it only if it controls Resolve through AppleScript.
- Documented: library validation limits what a program loads into itself. [Library validation entitlement](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.cs.disable-library-validation) Inferred: starting Resolve's own interpreter as a separate process needs no exception in Savinci. Resolve's `fuscript` has its own signature and entitlements (checked locally).
- `select_tool.py` needs `ffmpeg`. If the app includes it, that program is nested code and must be signed too. If not, each user needs it installed.

### Mac App Store

- Documented: App Store apps must use the App Sandbox. They must be self-contained, may not install code in shared locations, and may not read or write outside their container. [Review guidelines 2.4.5 and 2.5.2](https://developer.apple.com/app-store/review/guidelines/)
- Documented: a helper that a sandboxed app launches directly inherits that sandbox. [Apple sandbox violations](https://developer.apple.com/documentation/security/discovering-and-diagnosing-app-sandbox-violations)
- Documented: guideline 2.4.5 requires packaging with technologies provided in Xcode.
- Inferred: Savinci depends on a program inside another app, a connection to Resolve and media files anywhere on disk. That conflicts with these rules. No page names this exact case, and nobody has submitted it to App Review.

### Homebrew

- Documented: official casks must pass Homebrew's Gatekeeper checks and may not ask users to bypass Gatekeeper. Casks that fail get deprecated, disabled and removed. [Acceptable casks](https://docs.brew.sh/Acceptable-Casks), [Homebrew security](https://docs.brew.sh/Homebrew-Security-and-Supply-Chain)
- Documented: a GitHub project normally needs 30 forks, 30 watchers or 75 stars. If the owner submits it, that rises to 90 forks, 90 watchers or 225 stars. A repository under 30 days old is normally not eligible. [Homebrew acceptance policy](https://docs.brew.sh/Package-Acceptance-Policy)
- Documented: anyone can host a tap, which is a Git repository of casks. [Homebrew taps](https://docs.brew.sh/How-to-Create-and-Maintain-a-Tap) Since Homebrew 6.0.0, users must trust a tap that is not official. `brew install --cask user/repository/cask` trusts only that one cask. [Tap trust](https://docs.brew.sh/Tap-Trust)
- Documented: Homebrew puts the quarantine mark on cask downloads, so a cask does not avoid the first-launch check. [Homebrew security](https://docs.brew.sh/Homebrew-Security-and-Supply-Chain)
- Documented: a cask for an app that updates itself declares `auto_updates true`. `brew upgrade` still updates it when the installed copy looks older. [Homebrew FAQ](https://docs.brew.sh/FAQ)

### Updates

| Method | What the user does | What each release needs |
| --- | --- | --- |
| Sparkle | Accepts the update in the app | The signed file and an updated feed |
| Version check plus a link | Downloads and replaces the app | The signed file and a small check in the app |
| Manual download | Has to remember to look | The signed file |
| Homebrew | Runs `brew upgrade` | The signed file and a new cask version and checksum |

- Documented: Sparkle reads an RSS feed called an appcast from an HTTPS address. It accepts dmg and zip files. By default it checks every 24 hours and asks for permission on the second launch. [Sparkle setup](https://sparkle-project.org/documentation/)
- Documented: updates are signed with Sparkle's own EdDSA key as well. The private key sits in the login keychain and needs a backup. A lost key can be replaced if the app is also signed with Developer ID. [Sparkle setup](https://sparkle-project.org/documentation/)
- Documented: Sparkle recommends Developer ID and notarization "if possible", so it does not state them as a requirement. [Sparkle setup](https://sparkle-project.org/documentation/)
- Documented: Sparkle can limit an update to Apple silicon and to a minimum macOS version. [Sparkle publishing](https://sparkle-project.org/documentation/publishing/)
- Documented: Sparkle can be started from Swift code. [Sparkle in code](https://sparkle-project.org/documentation/programmatic-setup/) Outside Xcode's export, its helper programs must be re-signed one by one. Sparkle lists the commands. [Sparkle signing](https://sparkle-project.org/documentation/sandboxing/)
- Documented: GitHub gives the newest release file a fixed address ending in `/releases/latest/download/<file name>`. [GitHub release links](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases) Inferred: that address can serve both the website's download button and the appcast.
- Documented: a version check through GitHub's API needs no login for public data. The limit is 60 requests an hour per IP address. [GitHub rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)
- Inferred: Sparkle should be in the first public version. A version without it can only be replaced by hand.

## Open questions

Decisions for the owner:

- Is 99 USD a year acceptable? Without it, every user meets the blocked first launch, and the official Homebrew cask is out.
- Enrolling as an individual requires a legal name, which Apple shows as the seller on the App Store. [Apple enrollment](https://developer.apple.com/programs/enroll/) Whether macOS shows that name to people who download a Developer ID app was not confirmed.
- Will the GitHub repository be public? Public download links depend on it.

Untested:

- A real run of signing, notarizing and stapling with only the Command Line Tools.
- The first-launch dialogs on macOS 27, with and without notarization.
- A notarized Savinci starting Resolve's interpreter, including any permission prompts.
- Building with Sparkle without Xcode, re-signing its helpers, and updating from one version to the next.
- A Sparkle feed served from GitHub's latest-release address.
- Installing through a personal tap.
