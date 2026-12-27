#!/usr/bin/env python3
"""Checks the Help menu, the form for problem reports that it opens, the README's beginning and the licence.

Run: python3 test_help.py

It needs no Resolve and no internet. It checks the items of the Help menu and the addresses, but not that a click on an item
opens its address. It opens no browser, so it does not check that GitHub accepts the form.
"""
import hashlib
import json
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parent
FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"
WEBSITE = "https://sajgal.github.io/rejectotron-3000"  # The address is from section 1 of the spec, issue 27.
NEW_ISSUE = "https://github.com/sajgal/rejectotron-3000/issues/new"
# The words are from section 13 of the spec.
NOTICE = ("Rejectotron 3000 works with DaVinci Resolve Studio. It is an independent app, not affiliated with or endorsed by "
          "Blackmagic Design. DaVinci Resolve is a trademark of Blackmagic Design.")

# Stands in for the real AppDelegate, which needs Sparkle and opens a window.
PROGRAM = """
import AppKit

@MainActor final class AppDelegate: NSObject {
    @objc func showAbout(_ sender: Any?) {}
    @objc func checkForUpdates(_ sender: Any?) {}
    @objc func switchAutomaticChecks(_ sender: Any?) {}
    @objc func deletePreviews(_ sender: Any?) {}
    @objc func reportProblem(_ sender: Any?) {}
    @objc func openWebsite(_ sender: Any?) {}
}

let words = Array(CommandLine.arguments.dropFirst())
switch words[0] {
case "menu":
    _ = NSApplication.shared
    let help = makeMainMenu().items.last!
    print(help.title)
    for item in help.submenu!.items { print("\\(item.title)|\\(item.action!)") }
case "website": print(HelpPages.website.absoluteString)
case "form": print(HelpPages.problemForm(Versions(app: words[1], resolve: words[2], macOS: words[3], macModel: words[4])).absoluteString)
default: print(HelpPages.problemForm(.ofThisMac(resolve: words.count > 1 ? words[1] : nil)).absoluteString)
}
"""


def read_yaml(path):
    """Python has no YAML parser of its own. The Ruby of macOS has one."""
    program = "puts JSON.generate(YAML.safe_load(STDIN.read))"
    done = subprocess.run(["/usr/bin/ruby", "-ryaml", "-rjson", "-e", program], input=path.read_bytes(), stdout=subprocess.PIPE, check=True)
    return json.loads(done.stdout)


def form_fields(name="problem-report.yml"):
    """The ID of each field of the form -> the field."""
    return {field["id"]: field for field in read_yaml(FORMS / name)["body"] if field["type"] != "markdown"}


class HelpMenuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        contents = Path(folder.name) / "Test.app" / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        info = plistlib.loads((ROOT / "mac" / "Info.plist").read_bytes())
        info["CFBundleExecutable"], info["CFBundleShortVersionString"] = "help", "0.9.7"
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        main = Path(folder.name) / "main.swift"
        main.write_text(PROGRAM)
        cls.program = contents / "MacOS" / "help"
        sources = [ROOT / "mac" / "app" / name for name in ("HelpPages.swift", "MainMenu.swift")]
        subprocess.run(["swiftc", "-swift-version", "6", "-target", "arm64-apple-macos15.0", *sources, main, "-o", cls.program], check=True)

    def ask(self, *words):
        return subprocess.run([self.program, *words], stdout=subprocess.PIPE, universal_newlines=True, check=True).stdout.strip()

    def test_the_help_menu_has_both_items(self):
        self.assertEqual(["Help", "Report a Problem|reportProblem:", "Rejectotron 3000 Website|openWebsite:"], self.ask("menu").splitlines())

    def test_the_website_is_the_one_from_the_spec(self):
        self.assertEqual(WEBSITE, self.ask("website"))

    def test_the_address_opens_the_form_with_exactly_the_four_versions(self):
        address = self.ask("form", "0.9", "21.2.2", "15.1", "Mac14,2, Apple M2")
        self.assertEqual(NEW_ISSUE, address.split("?")[0])
        self.assertEqual([("template", "problem-report.yml"), ("app-version", "0.9"), ("resolve-version", "21.2.2"),
                          ("macos-version", "15.1"), ("mac-model", "Mac14,2, Apple M2")], parse_qsl(address.split("?")[1], strict_parsing=True))

    def test_every_character_arrives_in_its_own_field(self):
        odd = "1+1 & a=b #2 100% ?;/ \"ü\" \U0001f3ac"
        address = self.ask("form", odd, "2", "3", odd)
        query = address.split("?", 1)[1]
        self.assertRegex(query, r"^[A-Za-z0-9._~%=&-]+$")
        self.assertEqual("", urlsplit(address).fragment)
        found = parse_qs(query, strict_parsing=True)
        self.assertEqual(([odd], ["2"], ["3"], [odd]), tuple(found[name] for name in ("app-version", "resolve-version", "macos-version", "mac-model")))

    def test_the_versions_are_those_of_this_mac(self):
        def output(*command):
            return subprocess.run(command, stdout=subprocess.PIPE, universal_newlines=True, check=True).stdout.strip()

        found = dict(parse_qsl(urlsplit(self.ask("this Mac", "21.2.2")).query))
        self.assertEqual({
            "template": "problem-report.yml", "app-version": "0.9.7", "resolve-version": "21.2.2", "macos-version": output("sw_vers", "-productVersion"),
            "mac-model": "%s, %s" % (output("sysctl", "-n", "hw.model"), output("sysctl", "-n", "machdep.cpu.brand_string")),
        }, found)

    def test_without_resolve_the_field_says_so(self):
        found = dict(parse_qsl(urlsplit(self.ask("this Mac")).query))
        self.assertEqual("not found", found["resolve-version"])

    def test_every_field_that_the_app_fills_in_is_a_text_field_of_the_form(self):
        filled = parse_qsl(urlsplit(self.ask("form", "1", "2", "3", "4")).query)
        self.assertEqual("template", filled[0][0])
        fields = form_fields(filled[0][1])
        self.assertEqual(5, len(filled))
        for name, _ in filled[1:]:
            self.assertEqual("input", fields[name]["type"])  # GitHub fills in only text from an address.


class FormTest(unittest.TestCase):
    """The rules are from GitHub's pages "Syntax for GitHub's form schema" and "Common validation errors when creating issue forms"."""

    def setUp(self):
        self.form = read_yaml(FORMS / "problem-report.yml")
        self.fields = form_fields()

    def test_it_asks_for_the_versions_the_footage_and_what_happened(self):
        self.assertEqual({"app-version": True, "resolve-version": True, "macos-version": True, "mac-model": True, "what-happened": True, "footage": False},
                         {name: field.get("validations", {}).get("required", False) for name, field in self.fields.items()})

    def test_it_says_first_that_reports_are_public_and_what_to_leave_out(self):
        first = self.form["body"][0]
        self.assertEqual("markdown", first["type"])
        self.assertIn("Reports are public.", first["attributes"]["value"])
        self.assertIn("Leave out client and project names", first["attributes"]["value"])

    def test_github_accepts_its_keys(self):
        self.assertLessEqual({"name", "description", "body"}, set(self.form))
        self.assertLessEqual(set(self.form), {"name", "description", "body", "title", "labels", "assignees", "projects", "type"})
        self.assertGreater(len(self.form["name"]), 3)  # GitHub does not list a form with a shorter name.
        self.assertTrue(self.form["description"])
        ids, labels = [], []
        for field in self.form["body"]:
            self.assertLessEqual(set(field), {"type", "id", "attributes", "validations"})
            if field["type"] == "markdown":
                self.assertEqual({"value"}, set(field["attributes"]))
                continue
            self.assertIn(field["type"], ("input", "textarea"))
            self.assertRegex(field["id"], r"^[A-Za-z0-9_-]+$")
            self.assertLessEqual(set(field["attributes"]), {"label", "description", "placeholder", "value"})
            for value in field["attributes"].values():
                self.assertIsInstance(value, str)
            ids.append(field["id"])
            labels.append(field["attributes"]["label"])
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(labels), len(set(labels)))

    def test_a_visitor_cannot_skip_the_form(self):
        self.assertEqual({"blank_issues_enabled": False}, read_yaml(FORMS / "config.yml"))


class PublicTextTest(unittest.TestCase):
    def test_the_readme_begins_with_the_website_and_the_notice(self):
        beginning = (ROOT / "README.md").read_text().split("\n## ")[0]
        self.assertIn("(%s)" % WEBSITE, beginning)
        self.assertIn(NOTICE, beginning)

    def test_the_licence_is_mit_and_names_matej_sajgal(self):
        text = (ROOT / "LICENSE").read_text()
        self.assertRegex(text, r"\AMIT License\n\nCopyright \(c\) 2026 Matej Sajgal\n\nPermission is hereby granted, free of charge,")
        # The checksum is of the template at https://api.github.com/licenses/mit.
        words = " ".join(text[text.index("Permission"):].split())
        self.assertEqual("fe2a9817987f862eaced948f0468c7f51d2fedfc48c5c505b246a49a3870e9a5", hashlib.sha256(words.encode()).hexdigest())


if __name__ == "__main__":
    unittest.main()
