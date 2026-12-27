#!/usr/bin/env python3
"""Try the page in the app's own web view, with Page.swift and a stand-in for Resolve. You see no window. Resolve is not needed.

Run: python3 test_page.py

Add a case by writing a test in PageTest. tell() sends a command to the app's side, which DRIVER describes. look() says what the
page shows. The files that STAND_IN describes change the stand-in for Resolve. A failed test prints the log of the app's side.
"""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import test_server
from test_resolve import write_film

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

# The app's side of the page, in a window that nobody sees. It reads one command per line and answers with one line of JSON.
#   open PORT SECRET   load the page
#   show PROJECT       Resolve is ready and has this project open
#   cover              a message appears in place of the page
#   creating           whether a clean timeline is being created
#   reload             what Reload in the right-click menu does
#   crash              end WebKit's process for the page
#   return             the user comes back to the window
#   opened             the addresses that the page asked the app to open. Nothing really opens here
#   js SCRIPT          run the script in the page and answer with what it returns
DRIVER = """
import AppKit
import WebKit

let app = NSApplication.shared
app.setActivationPolicy(.prohibited) // No Dock icon, and it can never take the focus.
let page = Page()
// WebKit plays a video only in a window. This one is outside every screen.
let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 860), styleMask: .borderless, backing: .buffered, defer: false)
window.contentView = page.web
window.setFrameOrigin(NSPoint(x: -20000, y: -20000))
window.orderFrontRegardless()
var creating = false
page.onCreating = { creating = $0 }
var opened: [String] = []
page.onOpen = { opened.append($0.absoluteString) }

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
        case "return": page.checkAgain(); answer(true)
        case "opened": answer(opened)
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

CLIPS = [{"id": name, "path": ""} for name in ("a", "b", "c", "d")]  # Clip a gets a film in setUp.

# The real preview program, unless the film is a text with an exit code.
PREVIEW_PROGRAM = """#!/bin/bash
case $(head -c 6 "$1" | tr -d '\\0') in
  code*) exit "$(sed 's/code //' "$1")" ;;
esac
exec "%s" "$@"
"""
CANNOT_PLAY = "This clip can't play here. You can still decide from the frames."
OFFLINE = "The original file is offline. Connect its drive to play this clip."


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
        cls.real_program = Path(folder.name) / "make-preview"
        subprocess.run(["swiftc", *target, ROOT / "mac" / "preview" / "main.swift", "-o", cls.real_program], check=True)
        cls.real_film = Path(folder.name) / "film.mov"
        write_film(cls.real_film, frames=48)

    def setUp(self):
        super().setUp()
        self.film = self.folder / "film.mov"
        self.write_program(self.program, PREVIEW_PROGRAM % self.real_program)
        self.put_in_resolve([{**clip, "path": str(self.film)} if clip["id"] == "a" else clip for clip in CLIPS])
        with (self.code / "resolve_ops.py").open("a") as code:
            code.write(STAND_IN)
        self.set_project("one")
        self.ready_app()
        self.log = (self.folder / "log").open("w+")
        self.addCleanup(self.close_log)
        self.app = subprocess.Popen([self.driver], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True)
        self.addCleanup(self.stop_app)
        self.tell("open %d %s" % (self.port, test_server.SECRET))
        self.js("soundOn = false")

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

    def note(self):
        """The line on the clip, and its button if there is one."""
        return self.js(
            "const [line, button] = [$('#note span'), $('#note button')];"
            "return $('#note').hidden ? [] : button.hidden ? [line.textContent] : [line.textContent, button.textContent]"
        )

    def wait_for_note(self, *note):
        self.wait_until(lambda: self.note() == list(note), "The clip does not show %s" % (note,))

    def wait_until_it_plays(self):
        self.wait_until(lambda: self.js("return $('#poster').hidden && $('#video').currentTime > 0"), "The clip does not play")
        self.assertEqual(self.note(), [])

    def dialog(self):
        """The texts and buttons of the open dialog, or None."""
        return self.js(
            "return $('#dialog').open ? [...$('#dialog').querySelectorAll('h2, p, li, button')]"
            ".filter(e => !e.hidden).map(e => e.textContent) : null"
        )

    def test_clip_that_cannot_play_shows_its_still_frame_and_can_be_decided_on(self):
        self.show_clip("one", 1)
        self.wait_for_note(CANNOT_PLAY)
        self.assertFalse(self.js("return $('#poster').hidden"))
        for digit, decision, following in ((1, "no", "c"), (2, "yes", "d")):
            clip = self.look()["clip"]
            self.js("document.dispatchEvent(new KeyboardEvent('keydown', { key: '%d', code: 'Digit%d' }))" % (digit, digit))
            self.wait_for_clip(following)
            self.assertEqual(self.js("return data.decisions['%s']" % clip), decision)
        self.show_clip("one", 1)
        self.js("$('#skip').click()")
        self.wait_for_clip("c")

    def test_missing_file_plays_once_it_is_back(self):
        self.show_clip("one", 0)
        self.wait_for_note(OFFLINE)
        frame = lambda: self.js("return $('#strip .cell').style.backgroundImage")
        self.wait_until(frame, "There are no still frames")
        offline = frame()
        shutil.copy(self.real_film, self.film)
        self.wait_until_it_plays()
        self.wait_until(lambda: frame() != offline, "The still frames are the ones of the missing file")

    def check_fix_in_macos(self, code, line, button, address, steps=None):
        """The clip fails with this exit code and shows this line and button. Once the cause is gone, it plays after the return."""
        self.film.write_text("code %d" % code)
        self.show_clip("one", 0)
        self.wait_for_note(line, button)
        self.js("$('#note button').click()")
        if steps:
            self.assertEqual(self.dialog(), steps)
            self.js("$('#go').click()")
            self.assertIsNotNone(self.dialog(), "The steps are gone while the user needs them")
        self.wait_until(lambda: self.tell("opened") == [address], "The page was not opened")
        shutil.copy(self.real_film, self.film)
        self.js("await new Promise(done => setTimeout(done, 1200))")
        self.assertEqual(self.note(), [line, button])
        self.tell("return")
        self.wait_until_it_plays()
        self.assertIsNone(self.dialog())
        self.js("await deletePreviews()")
        self.wait_until_it_plays()  # With a new preview.

    def test_clip_plays_after_the_user_turns_on_access(self):
        self.check_fix_in_macos(
            3, "macOS blocks access to this footage. Turn on Rejectotron 3000 under Files & Folders.", "Open System Settings",
            "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders",
        )

    def test_clip_plays_after_the_user_turns_on_blackmagic_raw(self):
        self.check_fix_in_macos(
            4, "Blackmagic RAW playback is turned off on this Mac.", "Show Me How",
            "x-apple.systempreferences:com.apple.LoginItems-Settings.extension",
            steps=[
                "Turn on Blackmagic RAW playback",
                "Go to General > Login Items & Extensions and scroll down to Extensions.",
                "Click the ⓘ next to Blackmagic RAW Player.",
                "Turn on all three switches under Media Extensions.",
                "Close",
                "Open System Settings",
            ],
        )

    def test_clip_plays_after_the_user_installs_blackmagic_raw_player(self):
        self.check_fix_in_macos(
            5, "Install Blackmagic RAW Player to play this clip.", "Open the download page",
            "https://www.blackmagicdesign.com/products/blackmagicraw",
        )

    def test_steps_close_when_the_clip_fails_for_another_reason(self):
        self.film.write_text("code 4")
        self.show_clip("one", 0)
        self.wait_for_note("Blackmagic RAW playback is turned off on this Mac.", "Show Me How")
        self.js("$('#note button').click()")
        self.film.write_text("code 1")
        self.tell("return")
        self.wait_for_note(CANNOT_PLAY)
        self.assertIsNone(self.dialog())

    def test_preview_that_cannot_be_read_is_tried_once_more(self):
        self.write_program(self.program, '#!/bin/bash\necho no film > "${@: -1}"')
        self.film.touch()
        self.show_clip("one", 0)
        self.wait_for_note(CANNOT_PLAY)
        self.assertFalse(self.js("return $('#poster').hidden"))


if __name__ == "__main__":
    unittest.main()
