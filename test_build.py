#!/usr/bin/env python3
"""Builds the public app and its disk image from a copy of the code, and looks at the result.

Run: python3 test_build.py

It needs no Resolve. It needs rsvg-convert, like the build itself, and a macOS with "diskutil image attach". It never starts the app.
"""
import os
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NOTICE = ("Rejectotron 3000 works with DaVinci Resolve Studio. It is an independent app, not affiliated with or endorsed by "
          "Blackmagic Design. DaVinci Resolve is a trademark of Blackmagic Design.")


def copy_code(folder):
    """The build writes next to its script, so a copy keeps the builds in the real folder as they are."""
    shutil.copytree(ROOT / "mac", folder / "mac")
    for name in ("select_tool.py", "resolve_ops.py", "index.html"):
        shutil.copy(ROOT / name, folder)


def build(folder, *options, **settings):
    return subprocess.run([folder / "mac" / "build.sh", *options], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True, **settings)


class DiskImageTest(unittest.TestCase):
    """The user's way: open the image and copy the app out of it."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        folder = Path(folder.name)
        copy_code(folder)
        done = build(folder, "--release")
        if done.returncode:
            raise AssertionError(done.stdout)
        cls.volume = folder / "volume"
        image = folder / "build" / "release" / "Rejectotron-3000.dmg"
        # hdiutil attach sometimes fails with "Resource temporarily unavailable" while other parts of test_all.py do the same.
        subprocess.run(["diskutil", "image", "attach", "--nobrowse", "--readOnly", "--mountPoint", cls.volume, image], stdout=subprocess.DEVNULL, check=True)
        cls.addClassCleanup(subprocess.run, ["diskutil", "quiet", "eject", cls.volume], check=True)
        cls.app = folder / "copied" / "Rejectotron 3000.app"
        subprocess.run(["ditto", cls.volume / "Rejectotron 3000.app", cls.app], check=True)
        cls.info = plistlib.loads((cls.app / "Contents" / "Info.plist").read_bytes())

    def test_the_image_holds_the_app_and_a_shortcut_to_applications(self):
        self.assertEqual({"Rejectotron 3000.app", "Applications"}, {path.name for path in self.volume.iterdir() if path.name[0] != "."})
        self.assertEqual("/Applications", os.readlink(self.volume / "Applications"))

    def test_the_app_has_the_public_identifier_and_version(self):
        self.assertEqual("io.github.sajgal.rejectotron3000", self.info["CFBundleIdentifier"])
        self.assertEqual("0.9", self.info["CFBundleShortVersionString"])

    def test_the_signature_of_the_copied_app_is_valid(self):
        subprocess.run(["codesign", "--verify", "--strict", "--deep", self.app], check=True)

    def test_the_icon_has_every_size(self):
        icons = self.app.parent / "icon.iconset"
        subprocess.run(["iconutil", "-c", "iconset", self.app / "Contents" / "Resources" / self.info["CFBundleIconFile"], "-o", icons], check=True)
        sizes = {"icon_%dx%d%s.png" % (size, size, scale) for size in (16, 32, 128, 256, 512) for scale in ("", "@2x")}
        self.assertEqual(sizes, {path.name for path in icons.iterdir()})

    def test_the_about_window_has_the_independence_notice(self):
        program = (self.app / "Contents" / "MacOS" / self.info["CFBundleExecutable"]).read_bytes()
        self.assertIn(NOTICE.encode(), program)


class MissingToolTest(unittest.TestCase):
    def test_without_rsvg_convert_the_build_says_what_to_install_and_keeps_the_last_one(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            copy_code(folder)
            last = folder / "build" / "release" / "Rejectotron 3000.app"
            last.mkdir(parents=True)
            done = build(folder, "--release", env={**os.environ, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})
            self.assertEqual(1, done.returncode, done.stdout)
            self.assertIn("brew install librsvg", done.stdout)
            self.assertTrue(last.exists())


if __name__ == "__main__":
    unittest.main()
