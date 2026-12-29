#!/usr/bin/env python3
"""Builds the public app, its disk image and its appcast from a copy of the code, and looks at the result.

Run: python3 test_build.py

It needs no Resolve. It needs rsvg-convert, like the build itself, and a macOS with "diskutil image attach". It never starts the app.
The first run downloads Sparkle. The updates are signed with a key made for the test, never with the real one.
"""
import os
import plistlib
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NOTICE = ("Rejectotron 3000 works with DaVinci Resolve Studio. It is an independent app, not affiliated with or endorsed by "
          "Blackmagic Design. DaVinci Resolve is a trademark of Blackmagic Design.")


SPARKLE = "{http://www.andymatuschak.org/xml-namespaces/sparkle}"
PUBLIC_KEY_FILE = Path("mac") / "update-public-key.txt"
ARCHIVE = Path("build") / "sparkle" / ("Sparkle-%s.tar.xz" % re.search(r"^version=(.+)$", (ROOT / "mac" / "get-sparkle.sh").read_text(), re.MULTILINE)[1])
OFFLINE = {**os.environ, "https_proxy": "http://127.0.0.1:9"}  # Nothing listens there, so every download fails.


def get_sparkle(folder):
    """Unpack Sparkle. Only the first call on a Mac downloads it."""
    subprocess.run([ROOT / "mac" / "get-sparkle.sh", folder], check=True)
    return folder


def copy_code(folder):
    """The build writes next to its script, so a copy keeps the builds in the real folder as they are. It gets the archive of
    Sparkle too, but no key."""
    shutil.copytree(ROOT / "mac", folder / "mac")
    for name in ("select_tool.py", "resolve_ops.py", "index.html", "LICENSE"):
        shutil.copy(ROOT / name, folder)
    (folder / PUBLIC_KEY_FILE).unlink(missing_ok=True)
    if not (ROOT / ARCHIVE).exists():
        with tempfile.TemporaryDirectory() as unpacked:
            get_sparkle(unpacked)
    (folder / ARCHIVE).parent.mkdir(parents=True)
    shutil.copy(ROOT / ARCHIVE, folder / ARCHIVE)


def make_key(folder):
    """A private key for this test. The public one is next to it, with .pub at the end."""
    folder.mkdir()
    subprocess.run(["swift", ROOT / "mac" / "update-key.swift", "make-test", folder], check=True)
    return folder / "TEST-update-key"


def use_key(folder, key):
    """What Matej does once: put the public key where a release build reads it."""
    shutil.copy(str(key) + ".pub", folder / PUBLIC_KEY_FILE)


def commit(folder):
    """A release build needs its files in a commit. Returns the ID of the commit."""
    git = ["git", "-C", folder, "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "--quiet"], check=True)
    subprocess.run([*git, "add", "mac", "select_tool.py", "resolve_ops.py", "index.html", "LICENSE"], check=True)
    subprocess.run([*git, "commit", "--quiet", "--message", "Test"], check=True)
    return subprocess.run([*git, "rev-parse", "HEAD"], stdout=subprocess.PIPE, universal_newlines=True, check=True).stdout.strip()


def detach_images(folder):
    """The images in this folder that were still attached, with or without a volume. A folder can be deleted and its image stay."""
    done = subprocess.run(["hdiutil", "info", "-plist"], stdout=subprocess.PIPE, check=True)
    images = [image for image in plistlib.loads(done.stdout)["images"] if Path(folder).resolve() in Path(image["image-path"]).resolve().parents]
    for image in images:
        subprocess.run(["hdiutil", "detach", image["system-entities"][0]["dev-entry"]], stdout=subprocess.DEVNULL, check=True)
    return [image["image-path"] for image in images]


def build(folder, *options, **settings):
    done = subprocess.run([folder / "mac" / "build.sh", *options], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True, **settings)
    attached = detach_images(folder)
    if attached:
        raise AssertionError("The build left these disk images attached: {}".format(attached))
    return done


def pixels(picture, size, *places):
    """The colours at these places of a square picture, each from the left and the top."""
    bitmap = picture.with_suffix(".bmp")
    subprocess.run(["sips", "-s", "format", "bmp", picture, "--out", bitmap], stdout=subprocess.DEVNULL, check=True)
    content = bitmap.read_bytes()
    start, height, bits = struct.unpack_from("<I", content, 10)[0], struct.unpack_from("<i", content, 22)[0], struct.unpack_from("<H", content, 28)[0]
    width = (size * bits // 8 + 3) // 4 * 4  # The length of one row in bytes. The rows start at the bottom if the height is positive.
    offset = lambda x, y: start + (y if height < 0 else size - 1 - y) * width + x * bits // 8
    return [tuple(reversed(content[offset(x, y):offset(x, y) + 3])) for x, y in places]


class DiskImageTest(unittest.TestCase):
    """The user's way: open the image and copy the app out of it."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        folder = Path(folder.name)
        copy_code(folder)
        cls.key = make_key(folder / "key")
        use_key(folder, cls.key)
        cls.commit = commit(folder)
        done = build(folder, "--release", "--key", cls.key)
        if done.returncode:
            raise AssertionError(done.stdout)
        volume = folder / "volume"
        image = folder / "build" / "release" / "Rejectotron-3000.dmg"
        cls.app = folder / "copied" / "Rejectotron 3000.app"
        # hdiutil attach sometimes fails with "Resource temporarily unavailable" while other parts of test_all.py do the same.
        subprocess.run(["diskutil", "image", "attach", "--nobrowse", "--readOnly", "--mountPoint", volume, image], stdout=subprocess.DEVNULL, check=True)
        try:
            cls.on_image = {path.name: path.is_symlink() and os.readlink(path) for path in volume.iterdir() if path.name[0] != "."}
            subprocess.run(["ditto", volume / "Rejectotron 3000.app", cls.app], check=True)
        finally:
            subprocess.run(["diskutil", "quiet", "eject", volume], check=True)
        cls.image, cls.appcast = image, image.with_name("appcast.xml")
        cls.sparkle = get_sparkle(folder / "sparkle")
        cls.info = plistlib.loads((cls.app / "Contents" / "Info.plist").read_bytes())

    def test_the_image_holds_the_app_and_a_shortcut_to_applications(self):
        self.assertEqual({"Rejectotron 3000.app": False, "Applications": "/Applications"}, self.on_image)

    def test_the_app_has_the_public_identifier_and_version(self):
        self.assertEqual("io.github.sajgal.rejectotron3000", self.info["CFBundleIdentifier"])
        source = plistlib.loads((ROOT / "mac" / "Info.plist").read_bytes())
        for key in ("CFBundleShortVersionString", "CFBundleVersion"):
            self.assertRegex(self.info[key], r"^\d+\.\d+\.\d+$")
            self.assertEqual(source["CFBundleShortVersionString"], self.info[key])

    def test_the_app_names_the_commit_it_was_built_from(self):
        self.assertEqual(self.commit, self.info["SourceCommit"])

    def test_the_signature_of_the_copied_app_is_valid(self):
        subprocess.run(["codesign", "--verify", "--strict", "--deep", self.app], check=True)

    def test_the_app_has_only_the_entitlement_for_sparkle(self):
        done = subprocess.run(["codesign", "-d", "--entitlements", "-", "--xml", self.app], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        self.assertEqual({"com.apple.security.cs.disable-library-validation": True}, plistlib.loads(done.stdout))

    def test_sparkle_is_unchanged_and_has_its_licence_texts(self):
        def content(folder):
            return {path.relative_to(folder): os.readlink(path) if path.is_symlink() else path.read_bytes()
                    for path in folder.rglob("*") if path.is_symlink() or path.is_file()}

        original = content(self.sparkle / "Sparkle.framework")
        self.assertIn(Path("Versions/B/_CodeSignature/CodeResources"), original)
        self.assertEqual(original, content(self.app / "Contents" / "Frameworks" / "Sparkle.framework"))
        self.assertEqual((self.sparkle / "LICENSE").read_bytes(), (self.app / "Contents" / "Resources" / "Licences" / "Sparkle.txt").read_bytes())

    def test_the_app_has_its_own_licence_and_no_other_than_sparkles(self):
        licences = {path.name: path.read_bytes() for path in (self.app / "Contents" / "Resources" / "Licences").iterdir()}
        self.assertEqual({"Rejectotron 3000.txt", "Sparkle.txt"}, set(licences))
        self.assertEqual((ROOT / "LICENSE").read_bytes(), licences["Rejectotron 3000.txt"])

    def test_the_app_checks_at_the_public_address_and_installs_nothing_by_itself(self):
        self.assertEqual("https://github.com/sajgal/rejectotron-3000/releases/latest/download/appcast.xml", self.info["SUFeedURL"])
        self.assertEqual(Path(str(self.key) + ".pub").read_text().strip(), self.info["SUPublicEDKey"])
        self.assertIs(self.info["SUEnableAutomaticChecks"], True)
        self.assertIs(self.info["SUAutomaticallyUpdate"], False)
        self.assertIs(self.info["SUAllowsAutomaticUpdates"], False)  # Otherwise Sparkle's window offers to change it.

    def test_the_appcast_names_this_version_and_is_signed(self):
        channel = xml.etree.ElementTree.parse(self.appcast).getroot().find("channel")
        enclosure = channel.find("item/enclosure")
        self.assertEqual("io.github.sajgal.rejectotron3000", channel.findtext(SPARKLE + "bundleIdentifier"))
        self.assertEqual(self.info["CFBundleVersion"], channel.findtext("item/" + SPARKLE + "version"))
        self.assertEqual("https://github.com/sajgal/rejectotron-3000/releases/latest/download/Rejectotron-3000.dmg", enclosure.get("url"))
        self.assertEqual(str(self.image.stat().st_size), enclosure.get("length"))
        verify = [self.sparkle / "bin" / "sign_update", "--verify", "--ed-key-file", self.key]
        subprocess.run([*verify, self.image, enclosure.get(SPARKLE + "edSignature")], check=True)
        subprocess.run([*verify, self.appcast], check=True)

    def test_the_icon_has_every_size(self):
        icons = self.app.parent / "icon.iconset"
        subprocess.run(["iconutil", "-c", "iconset", self.app / "Contents" / "Resources" / self.info["CFBundleIconFile"], "-o", icons], check=True)
        sizes = {"icon_%dx%d%s.png" % (size, size, scale) for size in (16, 32, 128, 256, 512) for scale in ("", "@2x")}
        self.assertEqual(sizes, {path.name for path in icons.iterdir()})
        # The colours are from issue 46. The first place is on the green key, the second on the red one, both beside the white mark.
        # At 16 pixels the icon has its own drawing.
        for name, size, green, red in (("icon_16x16.png", 16, (13, 9), (2, 5)), ("icon_128x128.png", 128, (105, 60), (22, 60))):
            with self.subTest(name):
                self.assertEqual([(0x72, 0xB0, 0x1D), (0xC7, 0x3E, 0x1D)], pixels(icons / name, size, green, red))

    def test_the_program_has_the_independence_notice(self):
        program = (self.app / "Contents" / "MacOS" / self.info["CFBundleExecutable"]).read_bytes()
        self.assertIn(NOTICE.encode(), program)


class StoppedBuildTest(unittest.TestCase):
    """A build that stops at the start says why, and keeps the last one."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        copy_code(self.folder)
        # A new build would replace the app, so only a file inside shows that it is still the last one.
        self.last = [self.folder / "build" / kind / "Rejectotron 3000.app" / "of the last build" for kind in ("test", "release")]
        for file in self.last:
            file.parent.mkdir(parents=True)
            file.touch()

    def assert_stops(self, text, *options, code=1, **settings):
        done = build(self.folder, *options, **settings)
        self.assertEqual(code, done.returncode, done.stdout)
        self.assertIn(text, done.stdout)
        for file in self.last:
            self.assertTrue(file.exists(), "The last build is gone")
        return done.stdout

    def test_without_rsvg_convert_it_says_what_to_install(self):
        self.assert_stops("brew install librsvg", env={**os.environ, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})

    def test_a_release_needs_a_public_key(self):
        self.assert_stops("There is no public key in mac/update-public-key.txt.", "--release")
        (self.folder / PUBLIC_KEY_FILE).write_text("not a key\n")
        self.assert_stops("There is no public key in mac/update-public-key.txt.", "--release")

    def test_a_release_needs_its_files_in_a_commit(self):
        key = make_key(self.folder / "key")
        use_key(self.folder, key)
        self.assert_stops("is not in a git repository", "--release", "--key", key)
        commit(self.folder)
        changed, new = self.folder / "index.html", self.folder / "mac" / "app" / "New.swift"
        content = changed.read_text()
        changed.write_text(content + "<!-- new -->")
        self.assert_stops("index.html", "--release", "--key", key)
        changed.write_text(content)
        new.touch()
        self.assertIn("not committed", self.assert_stops("New.swift", "--release", "--key", key))

    def test_sparkle_cannot_be_downloaded_without_the_internet(self):
        shutil.rmtree(self.folder / "build" / "sparkle")
        self.assert_stops("The build needs the internet once", env=OFFLINE)
        self.assertEqual([], list((self.folder / "build" / "sparkle").iterdir()))

    def test_another_archive_of_sparkle_is_not_unpacked(self):
        archive = self.folder / ARCHIVE
        archive.write_bytes(archive.read_bytes() + b"x")
        self.assert_stops("wrong checksum", env=OFFLINE)
        self.assertFalse(archive.exists())

    def test_a_release_never_uses_a_local_address_and_a_test_build_never_another_one(self):
        self.assert_stops("--updates-from is only for test builds", "--release", "--updates-from", "http://localhost:8000", code=2)
        for address in ("https://github.com/sajgal/rejectotron-3000/releases/latest/download", "http://localhost.example.com:80", "http://localhost:80@example.com"):
            self.assert_stops("only on this Mac", "--updates-from", address, code=2)

    def test_a_private_key_that_does_not_fit_stays_out_of_the_output(self):
        use_key(self.folder, make_key(self.folder / "key"))
        other = make_key(self.folder / "other")
        commit(self.folder)
        damaged = self.folder / "damaged"
        damaged.write_text(other.read_text()[:-4] + "!")
        for key, text in ((other, "does not belong to the public key"), (damaged, "could not use the private key")):
            with self.subTest(key.name):
                output = self.assert_stops(text, "--release", "--key", key)
                self.assertNotIn(key.read_text()[:20], output)


class TestBuildTest(unittest.TestCase):
    def test_a_test_build_has_no_update_address(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            copy_code(folder)
            done = build(folder)
            self.assertEqual(0, done.returncode, done.stdout)
            info = plistlib.loads((folder / "build" / "test" / "Rejectotron 3000.app" / "Contents" / "Info.plist").read_bytes())
            self.assertEqual("local.rejectotron.dev", info["CFBundleIdentifier"])
            self.assertNotIn("SUFeedURL", info)
            self.assertNotIn("SourceCommit", info)
            self.assertFalse((folder / "build" / "test" / "appcast.xml").exists())


if __name__ == "__main__":
    unittest.main()
