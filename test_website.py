#!/usr/bin/env python3
"""Checks the website in website/ and the workflow that publishes it.

Run: python3 test_website.py

It needs no Resolve and no internet, so it checks the address of the download only by its form.
"""
import plistlib
import re
import struct
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "website"
WORKFLOW = ROOT / ".github" / "workflows" / "publish-website.yml"
DOWNLOAD = "https://github.com/sajgal/rejectotron-3000/releases/latest/download/Rejectotron-3000.dmg"
# The words are from section 13 of the spec, issue 27.
NOTICE = ("Rejectotron 3000 works with DaVinci Resolve Studio. It is an independent app, not affiliated with or endorsed by "
          "Blackmagic Design. DaVinci Resolve is a trademark of Blackmagic Design.")


class Page(HTMLParser):
    """What a browser finds in the page. Comments are left out."""

    def __init__(self, html):
        super().__init__()
        self.elements, self.links, self.text = [], {}, ""
        self.link = None
        self.feed(html)
        self.text = " ".join(self.text.split())

    def handle_starttag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))
        if tag == "a":
            self.link = dict(attributes)["href"]
            self.links.setdefault(self.link, "")

    def handle_endtag(self, tag):
        if tag == "a":
            self.link = None

    def handle_data(self, data):
        self.text += data
        if self.link:
            self.links[self.link] += data

    def loaded(self):
        """The addresses that a browser loads without a click, except those in styles."""
        for tag, attributes in self.elements:
            for name in ("src", "srcset", "poster", "data", "background"):
                if name in attributes:
                    yield attributes[name]
            if tag != "a" and attributes.get("href"):
                yield attributes["href"]


class WebsiteTest(unittest.TestCase):
    def setUp(self):
        self.html = (SITE / "index.html").read_text()
        self.page = Page(self.html)

    def test_the_page_loads_only_files_from_its_own_folder(self):
        loaded = list(self.page.loaded())
        self.assertIn("icon.svg", loaded)
        for address in loaded:
            with self.subTest(address):
                file = (SITE / address).resolve()
                self.assertIn(SITE, file.parents)
                self.assertTrue(file.is_file())

    def test_the_page_has_no_scripts_and_its_styles_load_nothing(self):
        for tag, attributes in self.page.elements:
            self.assertNotIn(tag, ("script", "iframe", "object", "embed", "form", "base"))
            self.assertEqual([name for name in attributes if name.startswith("on")], [])
            self.assertNotIn("http-equiv", attributes)
        self.assertNotRegex(self.html, r"(?i)@import|url\(|javascript:")

    def test_the_download_button_names_the_version_of_the_app_and_points_to_the_latest_release(self):
        version = plistlib.loads((ROOT / "mac" / "Info.plist").read_bytes())["CFBundleShortVersionString"]
        self.assertEqual(self.page.links.get(DOWNLOAD), "Download " + version)

    def test_the_page_says_how_to_pick_and_reject(self):
        """The words are from issue 46."""
        self.assertIn("Pick or reject each clip on your DaVinci Resolve timeline. Then create a new timeline without the rejected ones.", self.page.text)
        self.assertIn("Each clip plays with sound. Press Q to reject or W to pick, and the next clip starts. Press → to skip.", self.page.text)
        self.assertNotRegex(self.html, r"(?i)\byes\b|buttons no\b|<kbd>[12]</kbd>")

    def test_the_download_button_is_green(self):
        self.assertRegex(self.html, r"\.button \{[^}]*background: ?var\(--green\)")
        self.assertRegex(self.html, r"--green: ?#72B01D;")

    def test_the_page_has_the_independence_notice(self):
        self.assertIn(NOTICE, self.page.text)

    def test_every_picture_has_alternative_text(self):
        for tag, attributes in self.page.elements:
            if tag == "img":
                self.assertIn("alt", attributes)
                # Only the icon has an empty text, because the name of the app stands below it.
                self.assertTrue(attributes["alt"] or attributes["src"] == "icon.svg", attributes)

    def test_every_png_has_the_size_that_the_page_gives(self):
        pictures = [attributes for tag, attributes in self.page.elements if tag == "img" and attributes["src"].endswith(".png")]
        self.assertTrue(pictures)
        for attributes in pictures:
            with self.subTest(attributes["src"]):
                size = struct.unpack_from(">II", (SITE / attributes["src"]).read_bytes(), 16)  # A PNG file has its width and height there.
                self.assertEqual(size, (int(attributes["width"]), int(attributes["height"])))

    def test_the_icon_is_the_one_of_the_app(self):
        self.assertEqual((SITE / "icon.svg").read_bytes(), (ROOT / "mac" / "icon.svg").read_bytes())


class PublishingTest(unittest.TestCase):
    def setUp(self):
        self.workflow = re.sub(r"(^|\s)#.*", "", WORKFLOW.read_text())

    def test_it_starts_only_by_hand(self):
        self.assertEqual(re.findall(r"^on:(.*(?:\n[ \t]+.*)*)", self.workflow, re.MULTILINE), [" workflow_dispatch"])

    def test_it_publishes_only_the_folder_of_the_website(self):
        # Another step could add files to the folder or publish another one.
        steps = [re.sub(r"@v\d+$", "@version", step) for step in re.findall(r"\buses:\s*(.*)", self.workflow)]
        self.assertEqual(steps, ["actions/checkout@version", "actions/configure-pages@version", "actions/upload-pages-artifact@version", "actions/deploy-pages@version"])
        self.assertNotRegex(self.workflow, r"\brun:")
        self.assertEqual(re.findall(r"\bpath:\s*(.*)", self.workflow), ["website"])


if __name__ == "__main__":
    unittest.main()
