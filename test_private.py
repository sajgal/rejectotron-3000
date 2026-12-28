#!/usr/bin/env python3
"""Looks for private details of a Mac in the files that git publishes.

Run: python3 test_private.py

It needs no Resolve. It does not look at issues, names or pictures.
"""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# DRIVE and example.com are the placeholders for a drive and an address. A picture may have a name like icon@2x.png.
PRIVATE = re.compile(r"/Users/\w[^\s\"'`)]*|/Volumes/(?!DRIVE\b)\w[^\s\"'`)]*|[\w.%+-]+@(?!example\.com\b|2x\.png\b)[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b")


def tracked_files():
    """The files that git has or will have after the next commit. A new file counts too, but not one that git ignores."""
    done = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT, stdout=subprocess.PIPE, check=True)
    return sorted({ROOT / name.decode() for name in done.stdout.split(b"\0") if name})


class PrivateDetailsTest(unittest.TestCase):
    def test_no_file_has_a_path_of_a_mac_or_an_email_address(self):
        files = tracked_files()
        self.assertIn(ROOT / "README.md", files)
        for file in files:
            if not file.is_file():
                continue  # Deleted, but not committed yet.
            try:
                lines = file.read_text(encoding="utf-8").splitlines()
            except UnicodeDecodeError:
                continue  # A picture.
            for number, line in enumerate(lines, 1):
                with self.subTest(file="%s:%d" % (file.relative_to(ROOT), number)):
                    self.assertIsNone(PRIVATE.search(line), "This looks private")

    def test_it_knows_private_details_from_placeholders(self):
        # In two parts, so this file has none of them itself.
        for start, end in (("/Users", "/someone/film.mov"), ("/Volumes", "/Archive 1/film.mov"), ("some.one", "@mail.example.org"), ("someone", "@example.org")):
            self.assertTrue(PRIVATE.search("the file %s%s is" % (start, end)), end)
        for harmless in ("/Volumes/DRIVE/film.mov", "someone@example.com", "http://localhost:80@example.com", "icon_16x16@2x.png", "@MainActor", "actions/checkout@v7"):
            self.assertIsNone(PRIVATE.search(harmless), harmless)


if __name__ == "__main__":
    unittest.main()
