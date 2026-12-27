#!/usr/bin/env python3
"""Try the page in the app's own web view, with Page.swift and a stand-in for Resolve. No window opens. Resolve is not needed.

Run: python3 test_page.py

Add a case by writing a test in PageTest. tell() sends a command to the app's side, which DRIVER describes. look() says what the
page shows. The files that STAND_IN describes change the stand-in for Resolve. A failed test prints the log of the app's side.
"""
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import test_server

ROOT = Path(__file__).resolve().parent

# It adds to CLIPS_IN_RESOLVE from test_server.py. The file "project" has the ID of the open project, and each project
# has one timeline. While the file "hold" exists, reading a timeline waits, and the file "reading" says that it does.
STAND_IN = """
import pathlib, time
FOLDER = pathlib.Path(__file__).parent.parent

Project.GetUniqueId = lambda self: (FOLDER / "project").read_text()
Project.GetCurrentTimeline = lambda self: Timeline()
Timeline.GetUniqueId = lambda self: "timeline-of-" + (FOLDER / "project").read_text()

def get_timeline(project, timeline_id):
    if timeline_id != Timeline().GetUniqueId():
        raise NoSuchTimeline("gone")
    return Timeline()

def other_items_count(timeline):
    while (FOLDER / "hold").exists():
        (FOLDER / "reading").touch()
        time.sleep(0.01)
    return 0
"""

# The app's side of the page, without a window. It reads one command per line and answers with one line of JSON.
#   open PORT SECRET   load the page
#   show PROJECT       Resolve is ready and has this project open
#   cover              a message appears in place of the page
#   creating           whether a clean timeline is being created
#   reload             what Reload in the right-click menu does
#   crash              end WebKit's process for the page
#   js SCRIPT          run the script in the page and answer with what it returns
DRIVER = """
import AppKit
import WebKit

let app = NSApplication.shared
app.setActivationPolicy(.prohibited) // No Dock icon, and it can never take the focus.
let page = Page()
page.web.frame = NSRect(x: 0, y: 0, width: 1200, height: 860)
var creating = false
page.onCreating = { creating = $0 }

func answer(_ value: Any) {
    print(String(data: try! JSONSerialization.data(withJSONObject: ["answer": value]), encoding: .utf8)!)
    fflush(stdout)
}

@MainActor func untilStarted(_ load: () -> Void) async {
    await withCheckedContinuation { done in
        page.onStarted = {
            page.onStarted = nil
            done.resume()
        }
        load()
    }
}

@MainActor func run() async throws {
    for try await line in FileHandle.standardInput.bytes.lines {
        let part = line.split(separator: " ", maxSplits: 1).map(String.init)
        switch part[0] {
        case "open":
            let address = part[1].split(separator: " ").map(String.init)
            await untilStarted { page.open(port: Int(address[0])!, secret: address[1]) }
            answer(true)
        case "show": page.show(project: part[1]); answer(true)
        case "cover": page.cover(); answer(true)
        case "creating": answer(creating)
        case "reload": await untilStarted { _ = page.web.reload() }; answer(true)
        case "crash": await untilStarted { kill(page.web.value(forKey: "_webProcessIdentifier") as! pid_t, SIGKILL) }; answer(true)
        case "js":
            do { answer(try await page.web.callAsyncJavaScript(part[1], arguments: [:], in: nil, contentWorld: .page) ?? NSNull()) }
            catch { answer("ERROR \\\\(error)") }
        default: fatalError(line)
        }
    }
}

Task {
    try? await run()
    exit(0) // The test has closed the pipe.
}
app.run()
"""

CLIPS = [{"id": name, "path": ""} for name in ("a", "b", "c", "d")]


class PageTest(test_server.ServerTest):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.driver = Path(folder.name) / "page-driver"
        main = Path(folder.name) / "main.swift"
        main.write_text(DRIVER)
        sources = [ROOT / "mac" / "app" / name for name in ("Page.swift", "TestLog.swift")]
        target = ["-swift-version", "6", "-target", "arm64-apple-macos15.0", "-D", "TEST_BUILD"]
        subprocess.run(["swiftc", *target, *sources, main, "-o", cls.driver], check=True)

    def setUp(self):
        super().setUp()
        self.put_in_resolve(CLIPS)
        with (self.code / "resolve_ops.py").open("a") as code:
            code.write(STAND_IN)
        self.set_project("one")
        self.ready_app()
        self.log = (self.folder / "log").open("w+")
        self.addCleanup(self.close_log)
        self.app = subprocess.Popen([self.driver], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True)
        self.addCleanup(self.stop_app)
        self.tell("open %d %s" % (self.port, test_server.SECRET))

    def stop_app(self):
        self.app.kill()
        self.app.wait()
        self.app.stdin.close()
        self.app.stdout.close()

    def close_log(self):
        if not self._outcome.success:
            self.log.seek(0)
            print("Log of the app's side in %s:\n%s" % (self.id(), self.log.read()))
        self.log.close()

    def set_project(self, project):
        (self.folder / "project").write_text(project)

    def tell(self, command):
        self.app.stdin.write(command + "\n")
        self.app.stdin.flush()
        limit = threading.Timer(10, self.app.kill)
        limit.start()
        line = self.app.stdout.readline()
        limit.cancel()
        self.assertTrue(line, "The app's side gave no answer to: " + command)
        return json.loads(line)["answer"]

    def js(self, script):
        return self.tell("js " + script)

    def look(self):
        """The clip on screen, or the message in place of the clips, and whether a dialog is open."""
        return self.js(
            "const shown = typeof data === 'undefined' ? null : data, text = $('#message').hidden ? null : $('#message').textContent;"
            "return { timeline: shown && shown.timeline, clip: text ? null : shown.clips[now].id, message: text, dialog: $('#dialog').open }"
        )

    def wait_for_clip(self, clip):
        self.wait_until(lambda: self.look()["clip"] == clip, "The page does not show clip %s" % clip)

    def show_clip(self, project, number):
        """Open the project and go to the clip with this number, from 0."""
        self.set_project(project)
        self.tell("show " + project)
        self.wait_until(lambda: self.look()["timeline"] == "timeline-of-" + project, "The timeline was not read")
        self.js("show(%d)" % number)
        self.wait_for_clip(CLIPS[number]["id"])

    def test_each_project_returns_to_its_clip_after_a_message(self):
        self.show_clip("one", 2)
        self.tell("cover")
        self.assertIsNone(self.look()["clip"])
        self.show_clip("two", 1)
        for project, clip in (("one", "c"), ("two", "b")):
            self.tell("cover")
            self.set_project(project)
            self.tell("show " + project)
            self.wait_for_clip(clip)
            self.assertEqual(self.look()["timeline"], "timeline-of-" + project)

    def test_timeline_that_is_read_after_a_message_appeared_is_dropped(self):
        self.show_clip("one", 2)
        self.tell("cover")
        (self.folder / "hold").touch()
        self.tell("show one")
        self.wait_until((self.folder / "reading").exists, "The timeline is not being read")
        self.tell("cover")
        (self.folder / "hold").unlink()
        answers = "return performance.getEntriesByType('resource').filter(e => e.name.includes('/api/session') && e.responseEnd).length"
        self.wait_until(lambda: self.js(answers) == 2, "The answer did not arrive")
        self.js("await new Promise(done => setTimeout(done, 200))")  # Time in which the page could still show the clips.
        self.assertEqual(self.look(), {"timeline": "timeline-of-one", "clip": None, "message": "Reading the timeline from Resolve…", "dialog": False})
        self.tell("show one")
        self.wait_for_clip("c")

    def test_page_that_loads_again_returns_to_its_clip(self):
        self.show_clip("one", 2)
        for way in ("crash", "reload"):
            with self.subTest(way):
                self.tell(way)
                self.tell("show one")
                self.wait_for_clip("c")

    def test_creation_does_not_go_on_for_ever_after_the_page_loads_again(self):
        self.show_clip("one", 0)
        self.js("tellApp('creating')")
        self.assertTrue(self.tell("creating"))
        self.tell("reload")
        self.assertFalse(self.tell("creating"))


if __name__ == "__main__":
    unittest.main()
