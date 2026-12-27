#!/usr/bin/env python3
"""Updates a built app with Sparkle from an address on this Mac, and tries updates with a wrong signature.

Run: python3 test_update.py

You see no window. A small program clicks Install in place of the user. The app itself never starts. It needs no Resolve, but
what test_build.py needs. The key is made for the test, and the app has a bundle identifier of its own.
"""
import functools
import http.server
import plistlib
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

import test_build

IDENTIFIER = "local.rejectotron.update-test"

# It updates the app at the given path and clicks everything that leads to the update. It prints "installed", "nothing newer",
# or the errors of Sparkle.
INSTALLER = """
import AppKit
import Sparkle

@MainActor final class Clicks: NSObject, SPUUserDriver {
    func end(_ text: String) {
        print(text)
        exit(0)
    }
    func show(_ request: SPUUpdatePermissionRequest, reply: @escaping (SUUpdatePermissionResponse) -> Void) { end("asked for permission") }
    func showUserInitiatedUpdateCheck(cancellation: @escaping () -> Void) {}
    func showUpdateFound(with item: SUAppcastItem, state: SPUUserUpdateState, reply: @escaping (SPUUserUpdateChoice) -> Void) { reply(.install) }
    func showUpdateReleaseNotes(with downloadData: SPUDownloadData) {}
    func showUpdateReleaseNotesFailedToDownloadWithError(_ error: any Error) {}
    func showUpdateNotFoundWithError(_ error: any Error, acknowledgement: @escaping () -> Void) { end("nothing newer") }
    func showUpdaterError(_ error: any Error, acknowledgement: @escaping () -> Void) {
        var text = "refused"
        var next: NSError? = error as NSError
        while let error = next {
            text += " | \\(error.code) \\(error.localizedDescription)"
            next = error.userInfo[NSUnderlyingErrorKey] as? NSError
        }
        end(text)
    }
    func showDownloadInitiated(cancellation: @escaping () -> Void) {}
    func showDownloadDidReceiveExpectedContentLength(_ length: UInt64) {}
    func showDownloadDidReceiveData(ofLength length: UInt64) {}
    func showDownloadDidStartExtractingUpdate() {}
    func showExtractionReceivedProgress(_ progress: Double) {}
    func showReady(toInstallAndRelaunch reply: @escaping (SPUUserUpdateChoice) -> Void) { reply(.install) }
    func showInstallingUpdate(withApplicationTerminated isTerminated: Bool, retryTerminatingApplication: @escaping () -> Void) {}
    func showUpdateInstalledAndRelaunched(_ isRelaunched: Bool, acknowledgement: @escaping () -> Void) {
        acknowledgement()
        end("installed")
    }
    func dismissUpdateInstallation() {}
}

let host = Bundle(path: CommandLine.arguments[1])!
let clicks = Clicks()
let updater = SPUUpdater(hostBundle: host, applicationBundle: host, userDriver: clicks, delegate: nil)
try updater.start()
updater.checkForUpdates()
NSApplication.shared.setActivationPolicy(.prohibited)
NSApplication.shared.run()
"""


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class UpdateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.key = test_build.make_key(self.folder / "key")
        self.sparkle = test_build.get_sparkle(self.folder / "sparkle")
        self.site = self.folder / "code" / "build" / "test"  # The build puts the image and the appcast there.
        (self.folder / "code").mkdir()
        test_build.copy_code(self.folder / "code")
        script = self.folder / "code" / "mac" / "build.sh"
        changed = script.read_text().replace("local.rejectotron.dev", IDENTIFIER)
        self.assertIn(IDENTIFIER, changed)  # Otherwise this would use and delete what Sparkle keeps for the real test build.
        script.write_text(changed)
        self.addCleanup(self.forget_app)
        server = http.server.ThreadingHTTPServer(("localhost", 0), functools.partial(QuietHandler, directory=str(self.site)))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.address = "http://localhost:%d" % server.server_port

    @staticmethod
    def forget_app():
        """Sparkle keeps the time of the last check and its downloads under the identifier of the app."""
        subprocess.run(["defaults", "delete", IDENTIFIER], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (Path.home() / "Library" / "Preferences" / (IDENTIFIER + ".plist")).unlink(missing_ok=True)
        shutil.rmtree(Path.home() / "Library" / "Caches" / IDENTIFIER, ignore_errors=True)

    def build(self, version):
        done = test_build.build(self.folder / "code", "--updates-from", self.address, "--key", self.key, "--version", version)
        self.assertEqual(0, done.returncode, done.stdout)

    def version(self):
        return plistlib.loads((self.app / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"]

    def update(self):
        done = subprocess.run([self.installer, self.app], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        self.assertEqual(0, done.returncode, done.stderr)
        # Sparkle's installer is a job of macOS that ends a little later. Until then the next update fails.
        for _ in range(100):
            if IDENTIFIER not in subprocess.run(["launchctl", "list"], stdout=subprocess.PIPE, universal_newlines=True, check=True).stdout:
                return done.stdout.strip()
            time.sleep(0.1)
        self.fail("Sparkle's installer does not end")

    def assert_refused(self, reason):
        self.assertIn(reason, self.update())
        self.assertEqual("0.9", self.version())

    def sign(self, key, *arguments):
        done = subprocess.run([self.sparkle / "bin" / "sign_update", "--ed-key-file", key, *arguments], stdout=subprocess.PIPE, universal_newlines=True, check=True)
        return done.stdout.strip()

    def test_the_app_installs_the_next_version_and_refuses_a_wrong_signature(self):
        self.build("0.9")
        self.app = self.folder / "installed" / "Rejectotron 3000.app"
        subprocess.run(["ditto", self.site / "Rejectotron 3000.app", self.app], check=True)
        self.installer = self.folder / "installer"
        source = self.folder / "main.swift"
        source.write_text(INSTALLER)
        subprocess.run(["swiftc", "-swift-version", "6", "-target", "arm64-apple-macos15.0", "-F", self.sparkle, "-framework", "Sparkle",
                        "-Xlinker", "-rpath", "-Xlinker", self.sparkle, source, "-o", self.installer], check=True)
        self.assertEqual("nothing newer", self.update())

        self.build("0.10")
        appcast, image = self.site / "appcast.xml", self.site / "Rejectotron-3000.dmg"
        right = appcast.read_text()
        other = test_build.make_key(self.folder / "other")

        with self.subTest("The appcast has the signature of another key"):
            self.sign(other, appcast)
            self.assert_refused("The update feed is improperly signed")
        with self.subTest("The appcast was changed after it was signed"):
            appcast.write_text(right.replace("<title>0.10<", "<title>0.11<"))
            self.assertNotEqual(right, appcast.read_text())
            self.assert_refused("The update feed is improperly signed")
        with self.subTest("The disk image has the signature of another key"):
            appcast.write_text(right.replace(self.sign(self.key, "-p", image), self.sign(other, "-p", image)))
            self.assertNotEqual(right, appcast.read_text())
            self.sign(self.key, appcast)
            self.assert_refused("The update is improperly signed")

        appcast.write_text(right)
        self.assertEqual("installed", self.update())
        self.assertEqual("0.10", self.version())
        subprocess.run(["codesign", "--verify", "--strict", "--deep", self.app], check=True)


if __name__ == "__main__":
    unittest.main()
