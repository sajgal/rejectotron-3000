#!/usr/bin/env python3
"""Try the page in the app's own web view, with the Swift files that need no window, and a stand-in for Resolve.

You see no window. Resolve is not needed.

Run: python3 test_page.py

Add a case by writing a test in PageTest. tell() sends a command to the app's side, which DRIVER describes. look() says what the
page shows. The files that STAND_IN describes change the stand-in for Resolve. A failed test prints the log of the app's side.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import test_server
from test_resolve import write_film

ROOT = Path(__file__).resolve().parent

# It adds to CLIPS_IN_RESOLVE from test_server.py. The file "project" has the ID of the open project. Each project has two
# timelines with the same clips, "timeline-of-ID" and "second-of-ID". The first is open, or the second while the file "second"
# exists. While the file "deleted" exists, the first ones are deleted. While the file "hold" exists, reading a timeline waits,
# and the file "reading" says that it does. A creation goes on while the file "slow" exists. It fails if the file "fail" exists.
# Otherwise it writes the file "finished", and the clean timeline is the second one. Meanwhile "clean-of-ID" is unfinished.
STAND_IN = """
import pathlib, time
FOLDER = pathlib.Path(__file__).parent.parent

class Timeline(Timeline):
    def __init__(self, timeline_id):
        self.id = timeline_id
    GetUniqueId = lambda self: self.id
    GetName = lambda self: "Name of " + self.id

def all_timelines(project):
    names = ["second"] if (FOLDER / "deleted").exists() else ["timeline", "second"]
    return [Timeline(name + "-of-" + project.GetUniqueId()) for name in names]

Project.GetUniqueId = lambda self: (FOLDER / "project").read_text()
Project.GetName = lambda self: "Project " + self.GetUniqueId()
Project.GetTimelineCount = lambda self: len(all_timelines(self))
Project.GetCurrentTimeline = lambda self: all_timelines(self)[-1 if (FOLDER / "second").exists() else 0]

def get_timeline(project, timeline_id):
    for timeline in all_timelines(project):
        if timeline.GetUniqueId() == timeline_id:
            return timeline
    raise NoSuchTimeline("gone")

def other_items_count(everything, judged, each):
    while (FOLDER / "hold").exists():
        (FOLDER / "reading").touch()
        time.sleep(0.01)
    return 0

def has_unfinished_name(timeline):
    return timeline.GetUniqueId().startswith("clean")

Project.GetTimelineFromUniqueId = lambda self, timeline_id: Timeline(timeline_id)

def create_clean_timeline(project, original, rejected, remember, forget):
    remember("name", "clean-of-" + project.GetUniqueId())
    while (FOLDER / "slow").exists():
        time.sleep(0.01)
    forget("name", "clean-of-" + project.GetUniqueId())
    if (FOLDER / "fail").exists():
        raise ResolveError("It went wrong.")
    (FOLDER / "finished").touch()
    return "second-of-" + project.GetUniqueId(), "Cut v1", {}
"""

# The app's side of the page, in a window that nobody sees. It reads one command per line and answers with one line of JSON.
#   open PORT SECRET   load the page
#   show PROJECT       Resolve is ready and has this project open
#   timelines          project ID -> the ID of its timeline that the check asks about
#   answer JSON        Python has answered the check. The answer is the title of the message in place of the page, or null
#   click              the user clicks "Show the open timeline"
#   creating           whether a clean timeline is being created
#   quit               the user chooses Quit. The app's side ends if the app would
#   title              the title of the message in place of the page, or null
#   text               the text of that message, or null
#   closed             Resolve is closed, so a message appears in place of the page
#   python JSON        the app starts Python itself from now on. The list has the program, the code, both data folders and the
#                      preview program
#   resolve VERSION    this version of Resolve runs from now on
#   process ID         Resolve runs from now on with this process ID
#   check              what the app does every 2 seconds. The answer is the title of the message in place of the page, or null
#   running            the process ID of Python and the secrets in the cookies of the page, or null if Python is not ready
#   try again          the user clicks "Try Again"
#   later SECONDS      the clock that counts the restarts goes on by this much. It stands still otherwise
#   end network        end WebKit's process for requests
#   reload             what Reload in the right-click menu does
#   crash              end WebKit's process for the page
#   return             the user comes back to the window
#   opened             the addresses that the page asked the app to open. Nothing really opens here
#   size WIDTH HEIGHT  the user changes the size of the window
#   js SCRIPT          run the script in the page and answer with what it returns
DRIVER = """
import AppKit
import WebKit

let app = App.shared as! App
app.setActivationPolicy(.prohibited) // No Dock icon, and it can never take the focus.
let screen = Screen()
let page = screen.page
// WebKit plays a video only in a window. This one is outside every screen.
let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 860), styleMask: .borderless, backing: .buffered, defer: false)
window.contentView = page.web
window.setFrameOrigin(NSPoint(x: -20000, y: -20000))
window.orderFrontRegardless()
var check = ResolveCheck()
var creating = false
app.quitting = screen.quitting
// As in AppDelegate, the page is not in the window while a message is.
screen.onChange = { window.contentView = $0 == nil ? page.web : NSView() }
screen.onCreating = { creating = $0 }
final class Delegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply { screen.quitting.reply() }
}
let delegate = Delegate()
app.delegate = delegate
var opened: [String] = []
page.onOpen = { opened.append($0.absoluteString) }

var files: PythonFiles?
var process: pid_t = 1
var version = "100" // Nobody has tested it yet.
var later: TimeInterval = 0
screen.python.now = { later }

@MainActor func use(_ found: ResolveAnswer) {
    let running = ResolveProcess(id: process, age: 100)
    if let next = check.next(version: version, process: running, answer: found, now: ProcessInfo.processInfo.systemUptime) { screen.show(next) }
    if let timeline = found.timeline, let listId = found.listId { page.compare(timeline: timeline, listId: listId) }
}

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
    // FileHandle.bytes reads one pipe at a time in the whole process, and PythonServer uses it for the output of Python.
    let commands = AsyncStream<String> { commands in
        Thread.detachNewThread {
            while let line = readLine() { commands.yield(line) }
            commands.finish()
        }
    }
    for await line in commands {
        let part = line.split(separator: " ", maxSplits: 1).map(String.init)
        switch part[0] {
        case "open":
            let address = part[1].split(separator: " ").map(String.init)
            await untilStarted { page.open(ServerAddress(port: Int(address[0])!, secret: address[1])) }
            answer(true)
        case "show": screen.show(.ready(project: part[1])); answer(true)
        case "timelines": answer(page.timelines)
        case "answer":
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            let found = try decoder.decode(ResolveAnswer.self, from: Data(part[1].utf8))
            if !page.isOutdated(found) { use(found) }
            answer(screen.message?.title ?? NSNull())
        case "click": answer(screen.showOpenTimeline())
        case "creating": answer(creating)
        case "quit":
            // Like a click in the menu, it does not come from the main queue. That queue would wait until the app may quit.
            RunLoop.main.perform(inModes: [.common]) { MainActor.assumeIsolated { app.terminate(nil) } }
            answer(true)
        case "title": answer(screen.message?.title ?? NSNull())
        case "text": answer(screen.message?.text ?? NSNull())
        case "closed": screen.show(.closed); answer(true)
        case "python":
            let paths = try JSONDecoder().decode([String].self, from: Data(part[1].utf8)).map { URL(fileURLWithPath: $0) }
            files = PythonFiles(python: paths[0], code: paths[1], decisions: paths[2], previews: paths[3], previewProgram: paths[4])
            page.pythonStopped() // The one that the test started.
            answer(true)
        case "process": process = pid_t(part[1])!; answer(true)
        case "resolve": version = part[1]; answer(true)
        case "check":
            if let found = await screen.ask(ResolveCopy(process: process, version: version), { files! }) { use(found) }
            answer(screen.message?.title ?? NSNull())
        case "running":
            let cookies = await page.web.configuration.websiteDataStore.httpCookieStore.allCookies()
            if let server = screen.python.server, page.isStarted { answer([server.processId, cookies.map(\\.value)]) } else { answer(NSNull()) }
        case "try": screen.tryAgain(); answer(true)
        case "later": later += TimeInterval(part[1])!; answer(true)
        case "end":
            kill(page.web.configuration.websiteDataStore.value(forKey: "_networkProcessIdentifier") as! pid_t, SIGKILL)
            answer(true)
        case "return": page.checkAgain(); answer(true)
        case "opened": answer(opened)
        case "reload": await untilStarted { _ = page.web.reload() }; answer(true)
        case "crash": await untilStarted { kill(page.web.value(forKey: "_webProcessIdentifier") as! pid_t, SIGKILL) }; answer(true)
        case "size":
            let size = part[1].split(separator: " ").map { Double($0)! }
            window.setContentSize(NSSize(width: size[0], height: size[1]))
            answer(true)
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


JAVASCRIPT = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc"  # Comes with macOS.


class PageScriptTest(unittest.TestCase):
    def test_no_function_has_the_name_of_another_one(self):
        """In a page, the later one silently replaces the earlier one. The rules for modules make it an error."""
        before, _, rest = (ROOT / "index.html").read_text().partition("<script>")
        script = "\n" * before.count("\n") + rest.partition("</script>")[0]  # The error then has the line of index.html.
        with tempfile.NamedTemporaryFile("w", suffix=".js") as file:
            file.write(script)
            file.flush()
            check = "checkModuleSyntax(readFile(%s))" % json.dumps(file.name)
            done = subprocess.run([JAVASCRIPT, "-e", check], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual((done.returncode, done.stdout), (0, ""))


class PageTest(test_server.ServerTest):
    LONG_CREATION = 8  # Seconds. WebKit may stop a page that is not in a window, but it does so only after 3 to 6 seconds.

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.driver = Path(folder.name) / "page-driver"
        main = Path(folder.name) / "main.swift"
        main.write_text(DRIVER)
        sources = [ROOT / "mac" / "app" / name for name in ("Page.swift", "PythonKeeper.swift", "PythonServer.swift", "Quitting.swift", "ResolveCheck.swift",
                                                         "Screen.swift", "TestLog.swift")]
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
        self.python = self.ready_app()
        self.log = (self.folder / "log").open("w+")
        self.addCleanup(self.close_log)
        self.app = test_server.start_process([self.driver], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True)
        self.addCleanup(self.stop_app)
        self.tell("open %d %s" % (self.port, test_server.SECRET))
        self.js("soundOn = false")

    def stop_app(self):
        self.app.kill()
        self.app.wait()
        self.app.stdin.close()
        self.app.stdout.close()

    def close_log(self):
        if any(error for _, error in self._outcome.errors):  # "success" is always true during a cleanup.
            self.log.seek(0)
            print("Log of the app's side in %s:\n%s" % (self.id(), self.log.read()))
        self.log.close()

    def set_project(self, project):
        """Python may read the file at any time, so it must never see an empty one."""
        new = self.folder / "project.new"
        new.write_text(project)
        new.replace(self.folder / "project")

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
        self.tell("closed")
        self.assertIsNone(self.look()["clip"])
        self.show_clip("two", 1)
        for project, clip in (("one", "c"), ("two", "b")):
            self.tell("closed")
            self.set_project(project)
            self.tell("show " + project)
            self.wait_for_clip(clip)
            self.assertEqual(self.look()["timeline"], "timeline-of-" + project)

    def test_timeline_that_is_read_after_a_message_appeared_is_dropped(self):
        self.show_clip("one", 2)
        self.tell("closed")
        (self.folder / "hold").touch()
        self.tell("show one")
        self.wait_until((self.folder / "reading").exists, "The timeline is not being read")
        self.tell("closed")
        (self.folder / "hold").unlink()
        answers = "return performance.getEntriesByType('resource').filter(e => e.name.includes('/api/session') && e.responseEnd).length"
        self.wait_until(lambda: self.js(answers) == 2, "The answer did not arrive")
        self.js("await new Promise(done => setTimeout(done, 200))")  # Time in which the page could still show the clips.
        self.assertEqual(self.look(), {"timeline": "timeline-of-one", "clip": None, "message": "Reading the timeline from Resolve…", "dialog": False})
        self.tell("show one")
        self.wait_for_clip("c")

    def show_until(self, happened, message):
        """Ask the app to show the clips until this is true, as its check does every 2 seconds.

        A reload can cut off a request of the page. The app then loads the page once more, and that one was never asked.
        """

        def is_shown():
            self.tell("show one")
            return happened()

        self.wait_until(is_shown, message)

    def test_page_that_loads_again_returns_to_its_clip(self):
        self.show_clip("one", 2)
        for way in ("crash", "reload"):
            with self.subTest(way):
                self.tell(way)
                self.show_until(lambda: self.look()["clip"] == "c", "The page does not show clip c")

    def test_creation_does_not_go_on_for_ever_after_the_page_loads_again(self):
        self.show_clip("one", 0)
        self.js("tellApp('creating')")
        self.assertTrue(self.tell("creating"))
        self.tell("reload")
        self.assertFalse(self.tell("creating"))

    FINISHING = "Finishing your clean timeline"

    def start_creation(self, pause="slow", *clips):
        """The user rejects clip b and starts a creation. The file "pause" says where it waits. With clips, the timeline is edited
        just before."""
        self.show_clip("one", 1)
        self.js("decide('no'); askCreate()")
        if clips:
            self.edit(*clips)
        (self.folder / pause).touch()
        self.js("$('#go').click()")
        self.wait_until(lambda: self.tell("creating"), "The app does not know about the creation")

    def quit_during_creation(self, pause="slow", *clips):
        """The user chooses Quit before the creation is done."""
        self.start_creation(pause, *clips)
        self.tell("quit")
        self.wait_until(lambda: self.tell("title") == self.FINISHING, "The window does not say that the app is finishing")

    def wait_until_app_ends(self):
        self.assertEqual(self.app.wait(timeout=10), 0)

    def test_quit_during_a_creation_waits_until_the_timeline_is_finished(self):
        self.quit_during_creation()
        self.tell("quit")  # Quit twice is the same as once.
        time.sleep(self.LONG_CREATION)
        self.assertIsNone(self.app.poll())
        self.assertFalse((self.folder / "finished").exists())
        (self.folder / "slow").unlink()
        self.wait_until_app_ends()
        self.assertTrue((self.folder / "finished").exists())

    def test_failed_creation_shows_its_error_and_the_app_stays_open_until_the_next_quit(self):
        self.quit_during_creation()
        self.tell("quit")
        (self.folder / "fail").touch()
        (self.folder / "slow").unlink()
        self.wait_until(self.dialog, "There is no error")
        self.assertEqual(self.dialog(), ["The timeline was not created", "It went wrong.", "Close"])
        self.assertIsNone(self.tell("title"))
        self.assertFalse(self.tell("creating"))
        self.tell("quit")
        self.wait_until_app_ends()

    NOT_CREATED = "The timeline was not created. "
    CLOSED = "Open Resolve, then open your project and its timeline."

    def close_resolve(self):
        """The text of the message in place of the page."""
        self.tell("closed")
        return self.tell("text")

    def test_message_says_that_the_timeline_was_not_created_until_the_user_has_seen_it_in_the_page(self):
        """A Resolve that quits still says for a moment that it is ready, but the page cannot read the timeline any more."""
        self.quit_during_creation()
        self.js("window.realFetch = fetch; window.fetch = (path, o) => path.startsWith('/api/session') ? Response.json({ error: 'gone' }, { status: 409 }) : realFetch(path, o)")
        (self.folder / "fail").touch()
        (self.folder / "slow").unlink()
        self.wait_until(self.dialog, "There is no error")
        self.tell("show one")
        self.assertEqual(self.close_resolve(), self.NOT_CREATED + self.CLOSED)
        self.js("window.fetch = realFetch")
        self.tell("show one")
        self.wait_for_clip("c")
        self.assertEqual(self.dialog()[0], "The timeline was not created")
        self.assertEqual(self.close_resolve(), self.NOT_CREATED + self.CLOSED)
        self.tell("show one")
        self.wait_for_clip("c")
        self.js("$('#cancel').click()")
        self.assertIsNone(self.dialog())
        self.assertEqual(self.close_resolve(), self.CLOSED)

    def tell_python(self, python):
        """The app runs Python with this program from now on."""
        self.tell("python " + json.dumps([str(path) for path in (python, self.code, self.data, self.previews, self.program)]))

    def start_by_app(self):
        """From here on, the app starts Python itself, as in the built app. Python stops for good with the app's side."""
        self.python.kill()
        self.tell_python(sys.executable)
        self.wait_for_python()

    def app_check(self):
        """What the app does every 2 seconds. The result is the title of the message in place of the clips."""
        return self.tell("check")

    def wait_for_python(self):
        """Go on with the checks until the page of a new Python is ready. Returns the process ID and the secrets in the cookies."""
        self.wait_until(lambda: (self.app_check(), self.tell("running"))[1], "Python does not run")
        return self.tell("running")

    def show_clip_by_app(self, project, number):
        self.start_by_app()
        self.set_project(project)
        self.app_check()
        self.wait_for_timeline("timeline-of-" + project)
        self.js("show(%d)" % number)
        self.wait_for_clip(CLIPS[number]["id"])

    def crash_python(self):
        """Python stops by itself, and the app knows it."""
        process, _ = self.tell("running")
        os.kill(process, signal.SIGKILL)
        # The page may notice it a little earlier than the app.
        self.wait_until(lambda: "python: %d stopped" % process in self.read_log(), "The app does not know that Python has stopped")

    def return_to_clip(self, clip):
        """After a restart, the page shows this clip again."""
        self.wait_for_python()
        self.app_check()
        self.wait_for_clip(clip)

    def test_app_starts_python_again_and_returns_to_the_clip(self):
        self.show_clip_by_app("one", 2)
        old_process, [old_secret] = self.tell("running")
        self.crash_python()
        self.assertIsNone(self.look()["clip"])
        self.assertIsNone(self.tell("title"))
        self.return_to_clip("c")
        self.assertEqual(self.look()["timeline"], "timeline-of-one")
        process, [secret] = self.tell("running")
        self.assertNotEqual(process, old_process)
        self.assertNotEqual(secret, old_secret)
        self.js("decide('yes')")
        self.wait_until(lambda: (self.data / "timeline-of-one.json").exists(), "The new Python does not save")

    def controls(self):
        """The labels of the buttons for sound, preview speed and the overview, and whether the overview is open."""
        return self.js("return [$('#sound').ariaLabel, ...['#speed', '#toggle'].map(id => $(id).firstChild.data), !$('#grid').hidden]")

    def test_sound_button_shows_a_symbol_for_each_state(self):
        self.show_clip("one", 0)
        shown = lambda: self.js("return [$('#sound').ariaLabel, ...['on', 'off'].map(c => getComputedStyle($('#sound .' + c)).display !== 'none')]")
        self.assertEqual(shown(), ["Sound on", True, False])
        self.js("useSettings(false, 1)")
        self.assertEqual(shown(), ["Sound off", False, True])
        for state in (["Sound on", True, False], ["Sound off", False, True]):
            self.press("m", "KeyM")
            self.assertEqual(shown(), state)

    def lut_label(self):
        return self.js("return $('#lut').firstChild.data")

    # The color in the middle of the video, and of the canvas that covers it, or null if that is hidden. Both are of the same frame.
    COLORS = """
        const copy = new OffscreenCanvas(1, 1).getContext('2d'), video = $('#video'), canvas = $('#picture');
        copy.drawImage(video, video.videoWidth / 2, video.videoHeight / 2, 1, 1, 0, 0, 1, 1);
        const inVideo = [...copy.getImageData(0, 0, 1, 1).data].slice(0, 3), inCanvas = new Uint8Array(4);
        drawLut();
        gl.readPixels(canvas.width / 2, canvas.height / 2, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, inCanvas);
        return [inVideo, canvas.hidden ? null : [...inCanvas].slice(0, 3)]
    """.replace("\n", " ")

    def through_lut(self, *color):
        """What the LUT makes of this color, from 0 to 255 for red, green and blue."""
        return self.js("const c = new OffscreenCanvas(8, 8), d = c.getContext('2d'), p = new Uint8Array(4); d.fillStyle = 'rgb(%d,%d,%d)';" % color
                       + "d.fillRect(0, 0, 8, 8); paintThroughLut(c); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, p); return [...p].slice(0, 3)")

    def test_l_and_its_button_turn_the_lut_on_and_off_for_the_video_only(self):
        shutil.copy(self.real_film, self.film)
        self.show_clip("one", 0)
        self.wait_until_it_plays()
        self.assertEqual((self.lut_label(), self.js(self.COLORS)[1]), ("LUT off", None))
        self.assertTrue(self.press("l", "KeyL"))
        self.assertEqual(self.lut_label(), "LUT on")
        in_video, in_canvas = self.js(self.COLORS)
        for found, expected in zip(in_canvas, self.through_lut(*in_video)):
            self.assertAlmostEqual(found, expected, delta=6)
        self.assertNotEqual(in_video, in_canvas)
        self.assertEqual(self.js("return [$('#picture').width, $('#picture').height]"), self.js("return [$('#video').videoWidth, $('#video').videoHeight]"))
        self.js("show(1)")  # It cannot play, so the canvas must not show the last clip.
        self.assertTrue(self.js("return $('#picture').hidden"))
        self.js("show(0)")
        self.wait_until_it_plays()
        self.assertFalse(self.js("return $('#picture').hidden"))
        self.js("$('#lut').click()")
        self.assertEqual((self.lut_label(), self.js("return $('#picture').hidden")), ("LUT off", True))
        self.js("setView('grid')")
        self.assertFalse(self.press("l", "KeyL"))
        self.assertEqual(self.lut_label(), "LUT off")

    def test_lut_follows_the_video_and_a_jump_while_it_is_paused(self):
        shutil.copy(self.real_film, self.film)
        self.show_clip("one", 0)
        self.wait_until_it_plays()
        self.js("$('#lut').click(); window.drawn = 0; const paint = paintThroughLut; paintThroughLut = picture => { drawn++; paint(picture); }")
        self.wait_until(lambda: self.js("return drawn") > 5, "The canvas does not follow the video")
        self.js("$('#video').pause(); await new Promise(done => setTimeout(done, 300)); drawn = 0")
        # WebKit never finishes a jump of a paused video in this window, so the test sends the event for its end.
        self.js("$('#video').dispatchEvent(new Event('seeked'))")
        self.wait_until(lambda: self.js("return drawn") > 0, "The canvas does not follow a jump in a paused video")

    def test_lut_stays_as_the_user_left_it(self):
        self.show_clip_by_app("one", 0)
        for state in ("LUT on", "LUT off", "LUT on"):
            self.press("l", "KeyL")
            saved = self.data / "app settings.json"
            self.wait_until(lambda: saved.exists() and json.loads(saved.read_text()) == {"lut": state == "LUT on"}, "It was not saved")
            self.crash_python()  # The next Python and page know only what is on disk, as after a quit.
            self.return_to_clip("a")
            self.assertEqual(self.lut_label(), state)

    def test_last_of_two_quick_changes_of_the_lut_is_saved(self):
        self.show_clip("one", 0)
        self.js("for (let n = 0; n < 11; n++) $('#lut').click(); await lutSaved")
        self.assertEqual(json.loads((self.data / "app settings.json").read_text()), {"lut": True})

    def test_lut_keeps_v_log_grey_and_has_deep_shadows_and_bright_whites(self):
        """The codes for black, 18% grey and 90% white are from Panasonic's V-Log reference."""
        def shown(code):
            grey = round((code - 64) / 876 * 255)
            red, green, blue = self.through_lut(grey, grey, grey)
            self.assertLessEqual(max(red, green, blue) - min(red, green, blue), 1)
            return green / 255

        self.assertLess(shown(128), 0.02)
        self.assertAlmostEqual(shown(250), 0.086, delta=0.012)
        self.assertAlmostEqual(shown(433), 0.41, delta=0.02)
        self.assertAlmostEqual(shown(602), 0.877, delta=0.015)
        self.assertEqual(shown(940), 1)
        levels = [shown(code) for code in range(64, 941, 73)]
        self.assertEqual(levels, sorted(levels))

    def test_sound_speed_and_overview_stay_after_a_restart(self):
        self.show_clip_by_app("one", 0)
        self.assertEqual(self.controls(), ["Sound on", "1x", "Overview", False])
        self.js("$('#sound').click(); $('#speed').click()")
        self.assertEqual(self.controls(), ["Sound off", "1.5x", "Overview", False])
        self.crash_python()
        shutil.copy(self.real_film, self.film)  # Only now can the clip play, so the test makes no sound.
        self.return_to_clip("a")
        self.assertEqual(self.controls(), ["Sound off", "1.5x", "Overview", False])
        self.wait_until_it_plays()
        self.assertEqual(self.js("return [$('#video').muted, $('#video').playbackRate]"), [True, 1.5])
        self.js("$('#speed').click(); $('#toggle').click()")
        self.crash_python()
        self.return_to_clip("a")
        self.assertEqual(self.controls(), ["Sound off", "2x", "Review", True])
        self.js("$('#toggle').click()")
        self.crash_python()
        self.return_to_clip("a")
        self.assertEqual(self.controls(), ["Sound off", "2x", "Overview", False])

    def test_overview_stays_only_in_the_project_where_it_was_open(self):
        self.show_clip_by_app("one", 2)
        self.js("$('#toggle').click()")
        self.set_project("two")
        self.app_check()
        self.wait_for_timeline("timeline-of-two")
        self.js("show(1)")
        self.crash_python()
        self.return_to_clip("b")
        self.assertEqual(self.controls()[2:], ["Overview", False])
        self.set_project("one")
        self.app_check()
        self.wait_for_timeline("timeline-of-one")
        self.assertEqual(self.look()["clip"], "c")
        self.assertEqual(self.controls()[2:], ["Review", True])

    def test_clip_without_a_saved_decision_comes_back_in_review(self):
        """The decision about the last clip opens the overview."""
        self.show_clip_by_app("one", len(CLIPS) - 1)
        process, _ = self.tell("running")
        os.kill(process, signal.SIGSTOP)
        self.js("decide('no')")
        self.assertEqual(self.controls()[2:], ["Review", True])
        self.crash_python()
        self.return_to_clip(CLIPS[-1]["id"])
        self.assertEqual(self.controls()[2:], ["Overview", False])
        self.assertEqual(self.decisions(), {})

    STOPPED = "Rejectotron 3000 stopped working."

    INCOMPATIBLE = "Rejectotron 3000 does not work with Resolve %s yet"

    @staticmethod
    def newest_tested():
        """It changes after each test of a new Resolve, so it is read from the app."""
        return re.search(r'newestTestedVersion = "([\d.]+)"', (ROOT / "mac/app/ResolveCheck.swift").read_text()).group(1)

    def test_message_appears_after_three_restarts_until_the_user_tries_again(self):
        """The version is one that nobody has tested, but Python was ready with it."""
        self.show_clip_by_app("one", 2)
        for _ in range(2):  # "Try Again" sets the count back to zero.
            for _ in range(3):
                self.crash_python()
                self.return_to_clip("c")
            self.crash_python()
            self.assertEqual((self.tell("title"), self.tell("text")), (self.STOPPED, "Your decisions are saved."))
            self.assertEqual(self.app_check(), self.STOPPED)
            self.assertIsNone(self.tell("running"))
            self.tell("closed")
            self.assertEqual(self.tell("title"), self.STOPPED)
            self.tell("show one")
            self.tell("try again")
            self.assertIsNone(self.tell("title"))
            self.return_to_clip("c")

    def test_only_restarts_of_the_last_five_minutes_count(self):
        self.show_clip_by_app("one", 2)
        for seconds in (0, 100, 100, 101, 100):
            self.tell("later %d" % seconds)
            self.crash_python()
            self.assertIsNone(self.tell("title"))
            self.return_to_clip("c")
        self.tell("later 98")  # The third of these restarts was 299 seconds ago.
        self.crash_python()
        self.assertEqual(self.tell("title"), self.STOPPED)

    def test_start_that_fails_counts_as_a_stop(self):
        starts = self.folder / "starts"
        self.write_program(self.folder / "ends", '#!/bin/bash\necho start >> "%s"' % starts)
        self.tell("resolve " + self.newest_tested())
        for name, count in (("ends", 4), ("missing", None)):
            with self.subTest(name):
                self.tell_python(self.folder / name)
                self.wait_until(lambda: self.app_check() == self.STOPPED, "The app does not give up")
                if count:
                    self.assertEqual(starts.read_text().splitlines(), ["start"] * count)
                self.tell("try again")
        self.start_by_app()

    def test_python_that_never_starts_with_an_untested_version_has_the_screen_for_that_until_another_version_comes(self):
        self.write_program(self.folder / "ends", "#!/bin/bash")
        self.tell_python(self.folder / "ends")
        tested = self.newest_tested()
        for version, title in ((tested + ".1", self.INCOMPATIBLE % (tested + ".1")), ("100.1", self.INCOMPATIBLE % "100.1"), (tested, self.STOPPED)):
            with self.subTest(version):
                self.tell("resolve " + version)
                self.app_check()
                self.assertIsNone(self.tell("title"), "The screen about the old version is still there")
                self.wait_until(lambda: self.app_check(), "The app does not give up")
                self.assertEqual((self.tell("title"), self.tell("text")), (title, "Your decisions are saved."))
        self.tell_python(sys.executable)
        self.assertEqual(self.app_check(), self.STOPPED)
        self.tell("resolve 101")
        self.wait_for_python()
        self.app_check()
        self.wait_for_clip("a")

    def test_screen_after_failed_starts_makes_room_for_closed_and_the_next_start_of_resolve_tries_again(self):
        self.write_program(self.folder / "ends", "#!/bin/bash")
        self.tell_python(self.folder / "ends")
        shown = self.INCOMPATIBLE % "100"
        self.wait_until(lambda: self.app_check() == shown, "The app does not give up")
        self.tell("closed")
        self.assertEqual(self.tell("title"), "DaVinci Resolve is closed")
        self.assertEqual(self.app_check(), shown)  # The same copy of Resolve still runs.
        self.tell("closed")
        self.tell_python(sys.executable)
        self.tell("process 2")
        self.wait_for_python()
        self.app_check()
        self.wait_for_clip("a")

    def test_python_starts_again_and_returns_to_the_clip_when_resolve_has_another_version(self):
        self.show_clip_by_app("one", 2)
        old_process, [old_secret] = self.tell("running")
        self.app_check()
        self.assertEqual(self.tell("running")[0], old_process)
        self.tell("closed")
        self.tell("resolve 22.1")
        self.app_check()
        self.return_to_clip("c")
        process, [secret] = self.tell("running")
        self.assertNotEqual(process, old_process)
        self.assertNotEqual(secret, old_secret)
        self.wait_until(lambda: not self.is_running(old_process), "The old Python still runs")

    @staticmethod
    def is_running(process):
        """A process that has ended counts as running until its parent has taken note."""
        try:
            os.kill(process, 0)
        except ProcessLookupError:
            return False
        return True

    def test_screen_for_a_missing_function_keeps_the_clip_and_what_the_user_has_to_know(self):
        """The user has not seen in the page yet that there is no clean timeline."""
        self.show_clip("one", 2)
        lacking = 'answer {"state": "function missing"}'
        self.assertIsNone(self.tell(lacking))
        time.sleep(1.1)
        self.assertEqual(self.tell(lacking), self.INCOMPATIBLE % "100")
        self.assertEqual(self.tell("text"), "Your decisions are saved.")
        self.assertIsNone(self.look()["clip"])
        self.tell("show one")
        self.wait_for_clip("c")
        self.start_creation()
        self.js("window.realFetch = fetch; window.fetch = (path, o) => path.startsWith('/api/session') ? Response.json({ error: 'gone' }, { status: 409 }) : realFetch(path, o)")
        (self.folder / "fail").touch()
        (self.folder / "slow").unlink()
        self.wait_until(self.dialog, "There is no error")
        self.tell(lacking)
        time.sleep(1.1)
        self.assertEqual(self.tell(lacking), self.INCOMPATIBLE % "100")
        self.assertEqual(self.tell("text"), self.NOT_CREATED + "Your decisions are saved.")

    def test_clip_whose_decision_was_not_saved_comes_back_without_it(self):
        self.show_clip_by_app("one", 0)
        self.js("decide('yes')")
        self.wait_until(lambda: self.read_log().count("page: decided") == 1, "The decision was not saved")
        process, _ = self.tell("running")
        os.kill(process, signal.SIGSTOP)  # Python gets the next two decisions and never answers.
        self.js("decide('no'); decide('yes')")
        self.assertEqual(self.look()["clip"], "d")
        self.crash_python()
        self.return_to_clip("b")
        self.assertEqual(self.decisions(), {"a": "yes"})
        self.assertIsNone(self.dialog())
        self.js("decide('no')")
        self.wait_until(lambda: self.read_log().count("page: decided") == 2, "The decision was not saved")
        self.crash_python()
        self.return_to_clip("c")
        self.assertEqual(self.decisions(), {"a": "yes", "b": "no"})

    def test_decision_that_was_saved_without_an_answer_is_shown(self):
        with (self.code / "select_tool.py").open("a") as code:
            code.write("\nsave = decide\ndef decide(body):\n    save(body)\n    time.sleep(60)\n")
        self.show_clip_by_app("one", 1)
        self.js("decide('no')")
        self.wait_until(lambda: (self.data / "timeline-of-one.json").exists(), "The decision was not saved")
        self.crash_python()
        self.return_to_clip("b")
        self.assertEqual(self.decisions(), {"b": "no"})

    def test_decision_without_an_answer_is_not_shown_as_saved_while_python_runs(self):
        """WebKit has its own process for requests. If that ends, Python still runs."""
        self.show_clip_by_app("one", 1)
        process, _ = self.tell("running")
        os.kill(process, signal.SIGSTOP)
        self.js("decide('no')")
        self.tell("end network")
        self.wait_until(lambda: not self.tell("running"), "The page does not say that it got no answer")
        os.kill(process, signal.SIGCONT)
        self.return_to_clip("b")
        self.assertEqual(self.tell("running")[0], process)
        saved = self.data / "timeline-of-one.json"
        self.assertEqual(self.decisions(), json.loads(saved.read_text())["decisions"] if saved.exists() else {})

    CUT = ["The timeline was not created", "Rejectotron 3000 stopped and has started again. Your original timeline did not change.", "Close"]
    ASK = ["Delete \"Name of clean-of-one\"?", "This clean timeline was never finished. It may still hold rejected clips.",
           "Your original timeline did not change.", "Keep it", "Delete it"]

    def reject_and_create(self):
        """The user rejects clip b and starts a creation that waits after it has saved the ID of the unfinished timeline."""
        self.show_clip_by_app("one", 1)
        self.reject_and_create_on_this_clip()

    def reject_and_create_on_this_clip(self):
        """Clip b is on screen already."""
        (self.folder / "slow").touch()
        self.js("decide('no')")
        self.wait_until(lambda: "page: decided" in self.read_log(), "The decision was not saved")
        self.js("askCreate(); $('#go').click()")
        self.wait_until((self.data / "unfinished timelines.json").exists, "The creation did not start")
        self.assertTrue(self.tell("creating"))

    def see_cut_creation(self):
        """The page says that there is no timeline, then asks about the unfinished one, and nothing is created again."""
        self.wait_until(self.dialog, "The page says nothing")
        self.assertEqual(self.dialog(), self.CUT)
        self.js("$('#cancel').click()")
        self.wait_until(self.dialog, "The page does not ask")
        self.assertEqual(self.dialog(), self.ASK)
        self.assertEqual(self.look()["clip"], "c")
        self.assertFalse(self.tell("creating"))
        self.assertFalse((self.folder / "finished").exists())

    def test_creation_that_python_did_not_finish_is_not_tried_again(self):
        self.reject_and_create()
        self.crash_python()
        self.assertFalse(self.tell("creating"))
        (self.folder / "slow").unlink()
        self.return_to_clip("c")
        # If a message covers the page just as the clips appear, the app does all of this again.
        self.js("cover(); await load(data.timeline, tellNotCreated, 'c', data.project_id)")
        self.see_cut_creation()
        self.js("$('#cancel').click()")
        self.wait_until(lambda: (self.data / "unfinished timelines.json").read_text() == "{}", "The answer was not saved")
        self.crash_python()  # The next restart has nothing to say about it.
        self.return_to_clip("c")
        self.assertIsNone(self.dialog())

    def test_app_asks_once_about_a_timeline_that_resolve_makes_after_the_restart(self):
        with (self.code / "select_tool.py").open("a") as code:
            code.write("\nops.find_by_name = lambda project, name: ops.Timeline('clean-of-one') if (ops.FOLDER / 'made').exists() else None\n")
        entry = {"project": "one", "original": "timeline-of-one", "name": "name", "since": time.time()}
        (self.data / "unfinished timelines.json").write_text(json.dumps({"one name": entry}))
        self.show_clip_by_app("one", 2)
        self.app_check()
        self.assertIsNone(self.dialog())
        (self.folder / "made").touch()
        self.app_check()
        self.wait_until(self.dialog, "The page does not ask")
        self.assertEqual((self.dialog(), self.look()["clip"]), (self.ASK, "c"))
        # The user may be pressing the space bar to pause the video, and that must not answer.
        self.assertEqual(self.js("return document.activeElement.id"), "dialog")
        self.app_check()
        self.js("$('#cancel').click(); await new Promise(done => setTimeout(done, 100))")
        self.assertIsNone(self.dialog())
        self.assertEqual((self.data / "unfinished timelines.json").read_text(), "{}")

    def delete_unfinished_timeline(self, stand_in=""):
        """Python asks about an unfinished timeline at the first start. The user goes to clip c, opens the overview and deletes it."""
        unfinished = self.data / "unfinished timelines.json"
        unfinished.write_text(json.dumps({"clean-of-one": {"project": "one", "original": "timeline-of-one"}}))
        with (self.code / "select_tool.py").open("a") as code:
            code.write("\nops.delete_unfinished = lambda *_: None\n" + stand_in)
        self.show_clip_by_app("one", 2)
        self.assertEqual(self.dialog(), self.ASK)
        self.js("setView('grid'); $('#go').click()")
        self.wait_until(lambda: self.read_log().count("page: reading") == 2, "The page does not read the timeline again")
        self.assertEqual(unfinished.read_text(), "{}")
        self.wait_for_timeline("timeline-of-one")

    def test_clip_and_overview_stay_after_the_unfinished_timeline_was_deleted(self):
        self.delete_unfinished_timeline()
        self.assertIsNone(self.dialog())
        self.assertEqual((self.look()["clip"], self.controls()[2:]), ("c", ["Review", True]))

    def test_question_about_a_newer_timeline_still_comes_after_the_unfinished_timeline_was_deleted(self):
        self.delete_unfinished_timeline("ops.newer_timeline = lambda project, timeline: ops.Timeline('second-of-one')\n")
        self.wait_until(self.dialog, "The page does not ask")
        self.assertEqual(self.dialog()[0], "There is a newer timeline")
        self.assertEqual(self.look()["clip"], "c")
        self.js("$('#cancel').click()")
        self.assertIsNone(self.dialog())

    def test_question_about_a_newer_timeline_comes_once_for_a_timeline_without_clips(self):
        self.edit()
        (self.data / "unfinished timelines.json").write_text(json.dumps({"clean-of-one": {"project": "one", "original": "timeline-of-one"}}))
        with (self.code / "select_tool.py").open("a") as code:
            code.write("\nops.delete_unfinished = lambda *_: None\nops.newer_timeline = lambda project, timeline: ops.Timeline('second-of-one')\n")
        self.start_by_app()
        self.app_check()
        self.wait_until(self.dialog, "The page does not ask")
        self.assertEqual(self.dialog(), self.ASK)
        self.js("$('#go').click()")
        self.wait_until(lambda: (self.dialog() or [""])[0] == "There is a newer timeline", "The page does not ask")
        self.js("$('#cancel').click(); await new Promise(done => setTimeout(done, 100))")
        self.assertIsNone(self.dialog())

    def test_message_about_a_cut_creation_waits_for_another_message(self):
        self.show_clip_by_app("one", 1)
        self.js("tell('The previews were not deleted', ['It went wrong.'])")
        for _ in range(2):  # The app loads the page again if a message covers it. The user still sees this only once.
            self.js("await load(data.timeline, tellNotCreated, 'b', data.project_id)")
        self.assertEqual(self.dialog(), ["The previews were not deleted", "It went wrong.", "Close"])
        self.js("$('#cancel').click()")
        self.assertEqual(self.dialog(), self.CUT)
        self.js("$('#cancel').click()")
        self.assertIsNone(self.dialog())

    def test_app_stays_open_if_python_stops_while_it_waits_to_quit(self):
        self.reject_and_create()
        self.tell("quit")
        self.wait_until(lambda: self.tell("title") == self.FINISHING, "The window does not say that the app is finishing")
        self.crash_python()
        self.assertIsNone(self.tell("title"))
        self.return_to_clip("c")
        self.see_cut_creation()
        self.tell("quit")
        self.wait_until_app_ends()

    def end_creation_and_crash_during_the_next_read(self):
        self.reject_and_create()
        (self.folder / "reading").unlink(missing_ok=True)
        (self.folder / "hold").touch()
        (self.folder / "slow").unlink()
        self.wait_until((self.folder / "reading").exists, "The page does not read a timeline after the creation")
        self.crash_python()
        (self.folder / "hold").unlink()

    def test_app_opens_the_clean_timeline_if_python_stops_before_the_page_has_read_it(self):
        self.end_creation_and_crash_during_the_next_read()
        self.wait_for_python()
        self.app_check()
        self.wait_for_timeline("second-of-one")
        self.assertIsNone(self.dialog())

    def test_failure_of_a_creation_is_not_forgotten_if_python_stops_right_after_it(self):
        (self.folder / "fail").touch()
        self.end_creation_and_crash_during_the_next_read()
        self.return_to_clip("c")
        self.assertEqual(self.dialog(), self.CUT)

    def test_app_says_that_there_is_no_timeline_until_the_user_has_closed_the_message(self):
        self.reject_and_create()
        self.crash_python()
        self.return_to_clip("c")
        self.wait_until(self.dialog, "The page says nothing")
        self.assertEqual(self.close_resolve(), self.NOT_CREATED + self.CLOSED)
        self.return_to_clip("c")
        self.crash_python()  # The user has still not closed it.
        self.return_to_clip("c")
        self.see_cut_creation()
        self.assertEqual(self.close_resolve(), self.CLOSED)

    def test_message_after_a_creation_without_python_says_that_there_is_no_timeline(self):
        self.reject_and_create()
        self.crash_python()
        self.assertEqual(self.close_resolve(), self.NOT_CREATED + self.CLOSED)
        self.wait_until(lambda: self.app_check() is None, "Python does not run")  # Resolve is open again.
        self.assertEqual(self.close_resolve(), self.NOT_CREATED + self.CLOSED)
        self.tell("show one")
        self.wait_for_clip("c")
        self.see_cut_creation()

    def test_message_about_too_many_stops_says_that_there_is_no_timeline(self):
        self.show_clip_by_app("one", 1)
        for _ in range(3):
            self.crash_python()
            self.return_to_clip("b")
        self.reject_and_create_on_this_clip()
        self.crash_python()
        self.assertEqual((self.tell("title"), self.tell("text")), (self.STOPPED, "The timeline was not created. Your decisions are saved."))
        self.tell("try again")
        self.return_to_clip("c")
        self.see_cut_creation()

    def test_python_that_stops_under_a_message_runs_again_and_the_message_stays(self):
        self.show_clip_by_app("one", 2)
        self.tell("closed")
        self.crash_python()
        self.assertEqual(self.tell("title"), "DaVinci Resolve is closed")
        self.return_to_clip("c")

    def test_app_returns_after_a_stop_during_a_change_of_the_project_or_with_an_open_question(self):
        self.show_clip_by_app("one", 1)
        self.js("decide('no'); askCreate()")
        (self.folder / "hold").touch()
        self.set_project("two")
        self.app_check()
        self.wait_until((self.folder / "reading").exists, "The other timeline is not being read")
        self.crash_python()
        (self.folder / "hold").unlink()
        self.return_to_clip("a")
        self.assertEqual(self.look(), {"timeline": "timeline-of-two", "clip": "a", "message": None, "dialog": False})
        self.js("tell('A question', [], () => {})")
        self.set_project("one")
        self.crash_python()
        self.assertFalse(self.look()["dialog"])
        self.return_to_clip("c")

    def test_nothing_from_the_old_page_changes_what_the_app_remembers(self):
        self.show_clip_by_app("one", 2)
        self.crash_python()
        remembered = self.tell("timelines")
        self.js("tellApp('place', { project: 'one', timeline: 'second-of-one', clip: 'a' });"
                "tellApp('deciding', { number: 1, project: 'one', timeline: 'second-of-one', clip: 'a' }); tellApp('creating'); tellApp('started')")
        self.assertEqual(self.tell("timelines"), remembered)
        self.assertFalse(self.tell("creating"))
        self.assertIsNone(self.tell("running"))
        self.return_to_clip("c")
        self.assertEqual(self.look()["timeline"], "timeline-of-one")

    def test_reload_while_the_page_waits_for_answers_returns_to_the_clip(self):
        self.show_clip_by_app("one", 2)
        (self.folder / "hold").touch()
        self.js("api('/api/session').then(() => {})")
        self.wait_until((self.folder / "reading").exists, "Nothing is being read")
        self.tell("reload")
        (self.folder / "hold").unlink()
        self.return_to_clip("c")

        # The reload can cut off a request, and the app then loads the page once more. That can happen a few times, but it has to end.
        def has_settled():
            loads = self.read_log().count("page: started")
            time.sleep(0.5)
            self.app_check()
            return self.look()["clip"] == "c" and self.read_log().count("page: started") == loads

        self.wait_until(has_settled, "The page does not stop loading")

    def test_app_stays_open_if_the_timeline_changed_and_the_page_asks_again(self):
        self.quit_during_creation("hold", "a", "b", "c")
        (self.folder / "hold").unlink()
        self.wait_until(self.dialog, "The page does not ask again")
        self.assertIn("The timeline changed in Resolve", self.dialog()[1])
        self.assertIsNone(self.tell("title"))
        self.assertFalse((self.folder / "finished").exists())
        for _ in range(2):  # The user has not answered the question, so the next check must not forget it either.
            self.assertEqual(self.close_resolve(), self.NOT_CREATED + self.CLOSED)
            self.js("await new Promise(done => setTimeout(done, 100))")

        self.tell("show one")
        self.wait_until(self.dialog, "The page says nothing")
        self.assertEqual(self.dialog(), self.FAILED)

    FAILED = ["The timeline was not created", "Your original timeline did not change.", "Close"]

    def test_failed_creation_is_not_forgotten_after_a_reload(self):
        (self.folder / "fail").touch()
        self.start_creation()
        (self.folder / "slow").unlink()
        self.wait_until(self.dialog, "There is no error")
        self.tell("reload")
        self.show_until(lambda: self.dialog() == self.FAILED, "The page does not say that the timeline was not created")

    def test_message_that_the_user_closes_during_a_read_does_not_come_back(self):
        self.show_clip("one", 1)
        self.js("tellNotCreated(true)")
        (self.folder / "hold").touch()
        self.js("window.done = load(data.timeline, tellNotCreated, 'b', data.project_id); $('#cancel').click()")
        (self.folder / "hold").unlink()
        self.js("await done")
        self.assertIsNone(self.dialog())

    def test_answer_to_that_question_does_not_hide_a_stop_during_the_next_creation(self):
        self.start_creation("hold", "a", "b", "c")
        (self.folder / "slow").touch()
        (self.folder / "hold").unlink()
        self.wait_until(self.dialog, "The page does not ask again")
        self.js("$('#go').click()")
        self.wait_until(lambda: "page: not created seen" in self.read_log(), "The app does not know that the user has answered")
        self.assertTrue(self.tell("creating"))
        self.start_by_app()  # The Python of the creation stops.
        self.assertEqual(self.close_resolve(), self.NOT_CREATED + self.CLOSED)

    def test_quit_does_not_wait_for_a_question_or_a_read(self):
        self.show_clip("one", 1)
        self.js("decide('no'); askCreate()")
        (self.folder / "hold").touch()
        self.js("void load(data.timeline)")
        self.tell("quit")
        self.wait_until_app_ends()

    def test_app_does_not_wait_for_ever_if_the_page_crashes_during_a_creation(self):
        """Python finishes the timeline without the app."""
        self.quit_during_creation()
        self.app.stdin.write("crash\n")
        self.app.stdin.flush()
        self.wait_until_app_ends()

    def edit(self, *clips):
        """Edit the timeline in Resolve. A clip is its name, or its name and what is not the usual about it."""
        clips = [(clip, {}) if isinstance(clip, str) else clip for clip in clips]
        film = lambda name: {"path": str(self.film)} if name == "a" else {"path": ""}
        self.write_at_once("clips.json", [{"id": name, **film(name), **rest} for name, rest in clips])

    def check(self):
        """What the app does every 2 seconds. The result is the title of the message in place of the clips."""
        return self.tell("answer " + self.ask_resolve())

    def ask_resolve(self):
        pairs = ",".join(map(":".join, self.tell("timelines").items()))
        status, answer = self.ask("/api/resolve?timelines=" + pairs, Cookie="secret=" + test_server.SECRET)
        self.assertEqual(status, 200, answer)
        return answer.decode()

    def follow_edit(self, *clips):
        self.edit(*clips)
        self.check()
        names = [clip if isinstance(clip, str) else clip[0] for clip in clips]
        self.wait_until(lambda: self.js("return data.clips.map(c => c.id)") == names, "The page does not have the new clips")

    def decisions(self):
        return self.js("return Object.fromEntries(data.clips.filter(decision).map(c => [c.id, decision(c)]))")

    def info(self):
        return self.js("return $('#info span').textContent")

    def test_edit_keeps_the_clip_and_the_decisions(self):
        self.show_clip("one", 0)
        self.js("decide('yes')")
        self.js("decide('no')")
        self.wait_for_clip("c")
        self.follow_edit("a", "new", "b", ("c", {"start": 72}), "d", "last")
        self.assertEqual(self.look()["clip"], "c")
        self.assertEqual(self.decisions(), {"a": "yes", "b": "no"})
        self.assertEqual(self.info(), "4 of 6, 1.0 s")
        self.assertEqual(self.js("return $('#counts').textContent"), "1 picked, 1 rejected, 4 undecided")
        self.assertEqual(self.js("return [...$('#bar').children].map(e => e.className.trim())"), ["yes", "", "no", "now", "", ""])

    def press(self, key, code, *modifiers):
        """The answer is whether the page used the key. If not, macOS gets it."""
        held = "".join(", %s: true" % modifier for modifier in modifiers)
        return self.js("return !document.dispatchEvent(new KeyboardEvent('keydown', { key: '%s', code: '%s', cancelable: true%s }))" % (key, code, held))

    def test_q_rejects_and_w_picks_and_the_same_key_again_clears_it(self):
        for key, code, decision in (("q", "KeyQ", "no"), ("w", "KeyW", "yes"), ("Q", "KeyQ", "no")):
            with self.subTest(key):
                self.show_clip("one", 0)
                self.assertTrue(self.press(key, code))
                self.wait_for_clip("b")
                self.assertEqual(self.decisions(), {"a": decision})
                self.js("show(0)")
                self.press(key, code)
                self.assertEqual((self.look()["clip"], self.decisions()), ("a", {}))

    def test_the_keys_go_by_the_letter_and_not_by_the_place(self):
        """On a French keyboard, Q is where A is on others."""
        self.show_clip("one", 0)
        self.assertFalse(self.press("a", "KeyQ"))
        self.assertEqual(self.decisions(), {})
        self.press("q", "KeyA")
        self.assertEqual(self.decisions(), {"a": "no"})

    def test_number_keys_do_nothing(self):
        self.show_clip("one", 0)
        for number in "12":
            for place in ("Digit", "Numpad"):
                self.assertFalse(self.press(number, place + number))
        self.assertEqual((self.look()["clip"], self.decisions()), ("a", {}))

    def test_command_with_q_or_w_is_left_to_macos(self):
        self.show_clip("one", 0)
        self.assertFalse(self.press("q", "KeyQ", "metaKey"))
        self.assertFalse(self.press("w", "KeyW", "metaKey"))
        self.assertEqual((self.look()["clip"], self.decisions()), ("a", {}))

    def test_buttons_fit_in_the_smallest_window(self):
        smallest = re.search(r"contentMinSize = NSSize\(width: (\d+), height: (\d+)\)", (ROOT / "mac/app/AppDelegate.swift").read_text())
        self.show_clip("one", 0)
        self.tell("size %s %s" % smallest.groups())
        self.wait_until(lambda: self.js("return innerWidth") == int(smallest[1]), "The page does not have the new width")
        self.js("useSettings(false, 1.5); $('#info strong').textContent = 'A long name of a clip.mov'.repeat(4)")  # The longest texts.
        # How far the middle of each label is from the middle of its key. If the text wraps, the key is on the last line.
        distances = self.js("""
            const middle = box => (box.top + box.bottom) / 2, range = document.createRange();
            return Object.fromEntries([...$('#controls').querySelectorAll('button')].map(button => {
                range.selectNode(button.firstChild);
                return [button.id, Math.abs(middle(range.getBoundingClientRect()) - middle(button.querySelector('kbd').getBoundingClientRect()))];
            }))""".replace("\n", " "))
        self.assertEqual([name for name, distance in distances.items() if distance > 5], [], distances)
        self.assertLessEqual(self.js("return $('#skip').getBoundingClientRect().right"), int(smallest[1]))
        self.assertGreater(self.js("return $('#info').getBoundingClientRect().width"), 120, "The name of the clip has too little room")

    def test_reject_is_left_of_pick_and_both_show_their_keys(self):
        self.show_clip("one", 0)
        self.assertEqual(self.js("return [...$('#controls').querySelectorAll('.big')].map(b => [b.firstChild.data, b.querySelector('kbd').textContent])"),
                         [["Reject", "Q"], ["Pick", "W"]])
        left, right = self.js("return [...$('#controls').querySelectorAll('.big')].map(b => b.getBoundingClientRect().left)")
        self.assertLess(left, right)
        self.js("$('#controls').querySelectorAll('.big')[0].click()")
        self.js("$('#controls').querySelectorAll('.big')[1].click()")
        self.assertEqual(self.decisions(), {"a": "no", "b": "yes"})

    def test_decisions_from_before_the_new_words_are_read_and_their_file_stays_as_it_is(self):
        file, old = self.data / "timeline-of-one.json", '{"decisions": {"a": "yes", "b": "no", "c": "no"}}'
        file.write_text(old)
        self.show_clip("one", 3)
        self.assertEqual(self.js("return $('#counts').textContent"), "1 picked, 2 rejected, 1 undecided")
        self.js("setView('grid')")
        self.assertEqual(self.js("return [...$('#grid').children].map(tile => tile.querySelector('p').lastChild.textContent)"),
                         ["picked", "rejected", "rejected", "undecided"])
        self.assertEqual(file.read_text(), old)

    def test_message_after_a_creation_says_that_the_picked_clips_carried_over(self):
        self.show_clip("one", 0)
        self.js("decide('no'); askCreate(); $('#go').click()")
        self.wait_until(lambda: (self.dialog() or [""])[0] == '"Cut v1" is ready', "The page does not say that the timeline is ready")
        self.assertEqual(self.dialog()[1], "It has 0 clips and is open here and in Resolve. Your picked clips carried over.")

    def test_colours_of_picked_and_rejected_clips(self):
        """The colours are from the table in issue 46."""
        green, red, red_text, white = "rgb(114, 176, 29)", "rgb(199, 62, 29)", "rgb(226, 92, 59)", "rgb(255, 255, 255)"
        style = lambda selector, name: self.js("return getComputedStyle($(`%s`)).%s" % (selector, name))
        self.show_clip("one", 0)
        labels = [style("#no", "color"), style("#no", "borderTopColor"), style("#yes", "color"), style("#yes", "borderTopColor")]
        self.assertEqual(labels, [red_text, red, green, green])
        self.js("decide('no'); decide('yes'); show(0)")
        self.assertEqual([style("#no", "backgroundColor"), style("#no", "color")], [red, white])
        self.assertIn(red, style("#stage", "boxShadow"))
        self.assertEqual([style("#counts .n", "color"), style("#counts .y", "color")], [red_text, green])
        self.assertEqual([style("#bar > :nth-child(%d)" % n, "backgroundColor") for n in (1, 2)], [red, green])
        self.js("show(1)")
        self.assertEqual(style("#yes", "backgroundColor"), green)
        self.assertIn(green, style("#stage", "boxShadow"))
        self.js("setView('grid')")
        tiles = [[style("#grid > :nth-child(%d)" % n, "borderTopColor"), style("#grid > :nth-child(%d) p :last-child" % n, "color")] for n in (1, 2)]
        self.assertEqual(tiles, [[red, red_text], [green, green]])

    def read_log(self):
        return (self.folder / "log").read_text()

    def last_event(self):
        """The last line of the app's log."""
        return self.read_log().splitlines()[-1]

    def test_log_has_the_numbers_of_the_answers(self):
        self.show_clip("one", 0)
        self.js("decide('yes')")
        self.js("decide('no')")
        self.wait_for_clip("c")
        self.wait_until(lambda: "page: place one timeline-of-one c 1 yes 1 no" in self.read_log(), "The log does not have them")

    def test_clip_that_comes_back_with_an_undo_has_its_decision_again(self):
        self.show_clip("one", 1)
        self.js("decide('no')")
        self.follow_edit("a", "c", "d")
        self.assertEqual(self.decisions(), {})
        self.follow_edit("a", "b", "c", "d")
        self.assertEqual(self.decisions(), {"b": "no"})

    def test_decision_that_is_not_saved_yet_survives_an_edit(self):
        """The answer about the new list may be older than the decision."""
        self.show_clip("one", 1)
        self.js("window.realFetch = fetch; window.fetch = (path, o) => path === '/api/decision' ? new Promise(() => {}) : realFetch(path, o)")
        self.js("decide('no')")
        self.follow_edit("a", "b", "c", "d", "new")
        self.assertEqual(self.decisions(), {"b": "no"})

    def test_next_clip_appears_if_the_current_one_is_removed(self):
        self.show_clip("one", 1)
        self.follow_edit("a", "c", "d")
        self.assertEqual(self.look()["clip"], "c")
        self.follow_edit("a", "d")
        self.follow_edit("a", "new")  # The current clip was the last one.
        self.assertEqual(self.look()["clip"], "new")
        self.assertEqual(self.info(), "2 of 2, 1.0 s")

    def test_first_of_the_later_clips_that_are_left_appears(self):
        self.show_clip("one", 0)
        self.follow_edit("new", "d")
        self.assertEqual(self.look()["clip"], "d")

    def play_clip_a(self):
        shutil.copy(self.real_film, self.film)
        self.show_clip("one", 0)
        self.wait_until_it_plays()
        self.js("window.loads = 0; $('#video').addEventListener('loadstart', () => loads++)")

    def test_edit_of_other_clips_does_not_interrupt_the_video(self):
        self.play_clip_a()
        self.follow_edit("new", ("a", {"start": 24, "seconds": 2}), "c", ("d", {"source": [0, 5]}))
        self.js("await new Promise(done => setTimeout(done, 300))")
        self.assertEqual(self.js("return [loads, $('#video').paused, $('#poster').hidden]"), [0, False, True])
        self.assertEqual(self.info(), "2 of 4, 2.0 s")

    def frames(self):
        """The address of the still frames below the clip."""
        return self.js("return $('#strip .cell').style.backgroundImage")

    def test_trimmed_clip_gets_a_new_preview_and_new_still_frames(self):
        self.play_clip_a()
        self.js("decide('yes'); show(0)")
        self.wait_until_it_plays()
        self.wait_until(self.frames, "There are no still frames")
        before, length = self.frames(), self.js("return $('#video').duration")
        self.follow_edit(("a", {"source": [10, 22]}), "b", "c", "d")
        self.wait_until(lambda: self.frames() not in ("", before), "The still frames are the old ones")
        self.wait_until_it_plays()
        self.assertAlmostEqual(self.js("return $('#video').duration"), length / 2, places=1)
        self.assertEqual(self.look()["clip"], "a")
        self.assertEqual(self.decisions(), {"a": "yes"})

    def test_split_clip_keeps_the_decision_on_its_left_part(self):
        self.show_clip("one", 1)
        self.js("decide('no'); show(1)")
        self.follow_edit("a", ("b", {"source": [10, 22]}), ("right", {"source": [22, 34]}), "c", "d")
        self.assertEqual(self.look()["clip"], "b")
        self.assertEqual(self.decisions(), {"b": "no"})

    def test_overview_follows_an_edit_and_keeps_its_place(self):
        names = ["clip%d" % n for n in range(120)]
        self.edit(*names)
        self.set_project("one")
        self.tell("show one")
        self.wait_for_clip("clip0")
        self.js("decide('yes'); setView('grid'); $('#grid').scrollTop = 700")
        self.follow_edit("clip0", *names[2:], "new")
        self.assertEqual(self.js("return [view, $('#grid').scrollTop, $('#grid').children.length, $('#grid').hidden]"), ["grid", 700, 120, False])
        self.assertEqual(self.js("return $('#grid').firstChild.className"), "yes")
        self.js("$('#grid').children[1].click()")
        self.wait_for_clip("clip2")

    def test_open_question_stays_and_sends_the_list_that_it_was_about(self):
        self.show_clip("one", 1)
        self.js("decide('no'); askCreate()")
        question = self.dialog()
        self.follow_edit("a", "b", "c")
        self.assertEqual(self.dialog(), question)
        self.js("window.realFetch = fetch; window.fetch = (path, o) => {"
                "if (path === '/api/create') window.sent = JSON.parse(o.body).clips.map(c => c.id); return realFetch(path, o); }")
        self.js("$('#go').click()")
        self.wait_until(lambda: (self.dialog() or [""])[1:2] == ["The timeline changed in Resolve, so nothing was created yet. These are the new numbers."],
                        "The page does not ask again")
        self.assertEqual(self.js("return sent"), ["a", "b", "c", "d"])
        self.assertIn("It keeps 2 clips (0 picked, 2 skipped) and leaves out 1 rejected.", self.dialog()[2])
        self.assertEqual(self.look()["clip"], "c")

    def test_list_that_arrives_during_a_load_a_creation_or_a_message_is_dropped(self):
        interruptions = {
            "load": ("load(data.timeline, undefined, 'b')", "b"),
            "creation": ("busy = true", "b"),
            "message": ("cover()", None),
        }
        for what, (interruption, clip) in interruptions.items():
            with self.subTest(what):
                self.edit(*"abcd")
                self.js("busy = false")
                self.tell("closed")
                self.show_clip("one", 1)
                (self.folder / "reading").unlink(missing_ok=True)
                self.edit("a", "c", "d")
                (self.folder / "hold").touch()
                self.check()
                self.wait_until((self.folder / "reading").exists, "The new list is not being read")
                self.edit(*"abcd")
                self.js("window.done = false; const wait = () => updating ? setTimeout(wait, 10) : done = true; " + interruption + "; wait()")
                (self.folder / "hold").unlink()
                self.wait_until(lambda: self.js("return done"), "The new list did not arrive")
                self.wait_until(lambda: self.look()["clip"] == clip, "The page shows another clip")
                self.assertEqual(self.js("return data.clips.length"), 4)

    def test_next_clip_appears_if_the_current_one_is_gone_after_a_message_or_a_question(self):
        self.show_clip("one", 1)
        self.js("decide('no')")
        for way in ("message", "question"):
            with self.subTest(way):
                self.edit(*"abcd")
                self.tell("closed")
                self.tell("show one")
                self.wait_until(lambda: self.look()["clip"], "The clips are not shown")
                self.js("show(2)")
                if way == "message":
                    self.tell("closed")
                    self.edit("a", "b", "d")
                    self.tell("show one")
                else:
                    self.js("askCreate()")
                    self.edit("a", "b", "d")
                    self.js("$('#go').click()")
                self.wait_for_clip("d")

    def test_undo_after_all_clips_were_removed_returns_to_the_clip(self):
        self.show_clip("one", 2)
        self.follow_edit()
        self.wait_until(lambda: (self.look()["message"] or "").startswith("There are no clips"), "The page does not say that there are no clips")
        self.follow_edit(*"abcd")
        self.wait_for_clip("c")

    def test_still_frames_appear_once_resolve_has_finished_moving_the_clip(self):
        self.edit("a", ("b", {"moving": True}), "c", "d")
        self.show_clip("one", 1)
        self.wait_until(lambda: self.js("return !stripCache.has(keyOf(data.clips[1]))"), "The still frames did not fail")
        self.assertEqual(self.frames(), "")
        self.follow_edit("a", ("b", {"start": 24}), "c", "d")
        self.wait_until(self.frames, "There are no still frames")

    def test_still_frames_of_a_trim_that_was_undone_at_once_are_replaced(self):
        self.show_clip("one", 0)
        self.edit("a", "b", ("c", {"source": [10, 22]}), "d")
        self.js("show(2)")
        self.wait_until(lambda: "c:10-22" in self.frames(), "The page does not show what Resolve has now")
        self.edit(*"abcd")
        self.wait_until(lambda: "c:10-34" in self.frames(), "The still frames are the ones of the trimmed clip")

    def test_timeline_that_loses_all_clips_and_gets_new_ones(self):
        self.show_clip("one", 1)
        self.follow_edit()
        self.wait_until(lambda: (self.look()["message"] or "").startswith("There are no clips"), "The page does not say that there are no clips")
        self.follow_edit("x", "y")
        self.wait_for_clip("x")

    DELETED = "This timeline was deleted in Resolve"

    def wait_for_timeline(self, timeline):
        self.wait_until(lambda: (self.look()["timeline"], self.look()["message"]) == (timeline, None), "The page does not show " + timeline)

    def line(self):
        """The line that names the project and timeline after a change of the project."""
        return self.js("return $('#switched').textContent")

    def test_page_follows_the_open_project_and_returns_to_the_clip(self):
        self.show_clip("one", 2)
        self.assertEqual(self.line(), "")
        for project, clip in (("two", "a"), ("one", "c")):
            self.set_project(project)
            self.assertIsNone(self.check())
            self.wait_for_timeline("timeline-of-" + project)
            self.assertEqual(self.look()["clip"], clip)
            self.assertEqual(self.line(), 'Now showing "Name of timeline-of-%s" from the project "Project %s".' % (project, project))

    def test_line_about_the_project_goes_once_the_user_had_time_to_read_it(self):
        self.show_clip("one", 0)
        self.js("window.hasFocus = false; document.hasFocus = () => window.hasFocus; secondsToRead = 0.2")
        self.set_project("two")
        self.check()
        self.wait_until(self.line, "There is no line")
        self.js("await new Promise(done => setTimeout(done, 600))")
        self.assertNotEqual(self.line(), "")  # Resolve is still in front of the app.
        self.js("window.hasFocus = true")
        self.wait_until(lambda: not self.line(), "The line stays")

    def test_other_open_timeline_of_the_same_project_changes_nothing(self):
        self.show_clip("one", 2)
        (self.folder / "second").touch()
        reads = self.js("return reads")
        self.assertIsNone(self.check())
        self.assertEqual(self.look(), {"timeline": "timeline-of-one", "clip": "c", "message": None, "dialog": False})
        self.assertEqual(self.js("return reads"), reads)

    def test_deleted_timeline_comes_back_with_its_clip_and_decisions_after_an_undo(self):
        self.show_clip("one", 1)
        self.js("decide('no')")
        self.wait_for_clip("c")
        self.js("askCreate()")
        (self.folder / "deleted").touch()
        for _ in range(2):
            self.assertEqual(self.check(), self.DELETED)
        self.assertEqual((self.look()["clip"], self.look()["dialog"]), (None, False))
        (self.folder / "deleted").unlink()
        self.assertIsNone(self.check())
        self.wait_for_clip("c")
        self.assertEqual(self.look()["timeline"], "timeline-of-one")
        self.assertEqual(self.decisions(), {"b": "no"})
        self.assertEqual(self.line(), "")

    def test_timeline_that_was_deleted_while_another_project_was_open(self):
        self.show_clip("one", 2)
        self.set_project("two")
        self.check()
        self.wait_for_timeline("timeline-of-two")
        self.set_project("one")
        (self.folder / "deleted").touch()
        self.assertEqual(self.check(), self.DELETED)
        (self.folder / "deleted").unlink()
        self.check()
        self.wait_for_timeline("timeline-of-one")
        self.assertEqual(self.look()["clip"], "c")

    def test_button_on_the_screen_of_a_deleted_timeline_shows_the_open_one(self):
        self.show_clip("one", 2)
        (self.folder / "deleted").touch()
        late = self.ask_resolve()
        self.tell("answer " + late)
        self.tell("click")
        self.assertIsNone(self.tell("answer " + late))  # The check had asked before the click.
        self.wait_for_timeline("second-of-one")
        self.assertIsNone(self.tell("answer " + late))
        self.assertIsNone(self.check())
        (self.folder / "deleted").unlink()
        self.assertIsNone(self.check())
        self.assertEqual(self.look()["timeline"], "second-of-one")

    def test_deletion_of_a_timeline_that_the_user_is_leaving_is_not_shown(self):
        self.show_clip("one", 2)
        (self.folder / "deleted").touch()
        late = self.ask_resolve()
        (self.folder / "hold").touch()
        self.js("void load('second-of-one')")
        self.wait_until((self.folder / "reading").exists, "The other timeline is not being read")
        self.assertIsNone(self.tell("answer " + late))
        (self.folder / "hold").unlink()
        self.wait_for_timeline("second-of-one")

    def open_second(self, project):
        self.show_clip(project, 0)
        self.js("void load('second-of-%s')" % project)
        self.wait_for_timeline("second-of-" + project)

    def test_project_that_closes_again_before_its_timeline_is_read(self):
        """The page must not take the open timeline of the first project for the one of the second."""
        self.open_second("one")
        self.tell("show two")
        self.wait_until(lambda: self.last_event().endswith("page: not read"), "The page does not drop the read")
        self.assertIsNone(self.check())
        self.wait_for_timeline("second-of-one")

    def test_button_on_the_screen_of_a_deleted_timeline_after_another_project_was_opened(self):
        self.open_second("two")
        self.show_clip("one", 2)
        (self.folder / "deleted").touch()
        self.assertEqual(self.check(), self.DELETED)
        self.set_project("two")
        self.tell("click")
        self.wait_until(lambda: self.last_event().endswith("page: not read"), "The page does not drop the read")
        self.assertIsNone(self.check())
        self.wait_for_timeline("second-of-two")

    def test_decision_that_fails_after_a_change_of_the_project_leaves_the_new_timeline_alone(self):
        (self.data / "timeline-of-two.json").write_text('{"decisions": {"b": "yes"}}')
        self.show_clip("one", 1)
        self.js("window.realFetch = fetch; window.fetch = (path, o) =>"
                "path === '/api/decision' ? new Promise(done => window.fail = () => done(Response.json({ error: 'no' }, { status: 409 }))) : realFetch(path, o)")
        self.js("decide('no')")
        self.set_project("two")
        self.check()
        self.wait_for_timeline("timeline-of-two")
        self.js("fail()")
        self.wait_until(lambda: self.look()["dialog"], "The page does not say that the decision was not saved")
        self.assertEqual(self.decisions(), {"b": "yes"})
        self.assertEqual(self.tell("timelines"), {"one": "timeline-of-one", "two": "timeline-of-two"})

    def test_keys_and_buttons_do_nothing_while_another_timeline_is_read(self):
        self.show_clip("one", 1)
        (self.folder / "hold").touch()
        self.set_project("two")
        self.check()
        self.wait_until((self.folder / "reading").exists, "The other timeline is not being read")
        self.js("for (const key of ['q', 'w', 'g', 'ArrowRight']) document.dispatchEvent(new KeyboardEvent('keydown', { key }));"
                "$('#toggle').click(); $('#bar').children[2].click()")
        self.assertEqual(self.look()["message"], "Reading the timeline from Resolve…")
        self.assertEqual(self.js("return now"), 1)
        self.assertTrue(self.js("return $('#review').hidden && $('#grid').hidden"))
        (self.folder / "hold").unlink()
        self.wait_for_timeline("timeline-of-two")
        self.assertEqual(list(self.data.glob("*.json")), [])

    def test_question_about_the_old_project_closes(self):
        self.show_clip("one", 1)
        self.js("decide('no'); askCreate()")
        self.assertIsNotNone(self.dialog())
        self.set_project("two")
        self.check()
        self.wait_for_timeline("timeline-of-two")
        self.assertIsNone(self.dialog())

    def test_first_project_was_edited_meanwhile(self):
        self.show_clip("one", 1)
        self.set_project("two")
        self.check()
        self.wait_for_timeline("timeline-of-two")
        self.js("setView('grid')")
        self.edit("a", "c", "d")
        self.set_project("one")
        self.check()
        self.wait_for_clip("c")
        self.assertEqual(self.js("return view"), "review")

    def note(self):
        """The line on the clip, and its button if there is one."""
        return self.js(
            "const [line, button] = [$('#note span'), $('#note button')];"
            "return $('#note').hidden ? [] : button.hidden ? [line.textContent] : [line.textContent, button.textContent]"
        )

    def wait_for_note(self, *note):
        self.wait_until(lambda: self.note() == list(note), "The clip does not show %s" % (note,))

    def wait_until_it_plays(self):
        self.wait_until(lambda: self.js("return $('#loading').hidden && $('#poster').hidden && $('#video').currentTime > 0"), "The clip does not play")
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
        self.press("q", "KeyQ")
        self.wait_for_clip("c")
        self.press("w", "KeyW")
        self.wait_for_clip("d")
        self.assertEqual(self.decisions(), {"b": "no", "c": "yes"})
        self.show_clip("one", 1)
        self.js("$('#skip').click()")
        self.wait_for_clip("c")

    def pretend_length(self, seconds):
        """The film of the tests is short, so the page sees a paused video of this length, which starts at 0."""
        self.js("let time = 0; const video = $('#video'); video.pause();"
                "Object.defineProperty(video, 'duration', { configurable: true, value: %s });"
                "Object.defineProperty(video, 'currentTime', { configurable: true, get: () => time, set: value => { time = value; } })" % seconds)

    def video_time(self):
        return self.js("return $('#video').currentTime")

    def test_e_and_its_button_jump_15_percent_ahead_but_not_past_the_end(self):
        self.show_clip("one", 0)
        self.pretend_length(20)
        self.assertEqual(self.js("return [$('#ahead').ariaLabel, $('#ahead').textContent]"), ["15% ahead", "E"])
        self.assertTrue(self.press("e", "KeyE"))
        self.assertAlmostEqual(self.video_time(), 3)
        self.js("$('#ahead').click()")
        self.assertAlmostEqual(self.video_time(), 6)
        self.assertTrue(self.press("e", "KeyE", "repeat"))
        self.assertAlmostEqual(self.video_time(), 6)
        for time in (9, 12, 15, 18, 20 * 0.999):
            self.press("E", "KeyE")
            self.assertAlmostEqual(self.video_time(), time)
        self.assertEqual((self.look()["clip"], self.decisions()), ("a", {}))

    def test_e_jumps_further_in_a_longer_clip(self):
        for length, seconds in ((4, 0.6), (140, 21)):
            with self.subTest(length):
                self.show_clip("one", 0)
                self.pretend_length(length)
                self.press("e", "KeyE")
                self.assertAlmostEqual(self.video_time(), seconds)

    def test_e_keeps_a_paused_clip_paused_and_a_playing_one_playing(self):
        shutil.copy(self.real_film, self.film)
        self.show_clip("one", 0)
        self.wait_until_it_plays()
        self.press("e", "KeyE")
        self.assertFalse(self.js("return $('#video').paused"))
        self.js("$('#video').pause(); $('#video').currentTime = 0")
        self.press("e", "KeyE")
        self.assertTrue(self.js("return $('#video').paused"))
        self.assertAlmostEqual(self.video_time(), self.js("return $('#video').duration") * 0.15, places=2)

    def test_e_does_nothing_without_a_preview_or_in_the_overview(self):
        self.show_clip("one", 1)
        self.wait_for_note(CANNOT_PLAY)
        self.press("e", "KeyE")
        self.assertEqual((self.look()["clip"], self.video_time(), self.note()), ("b", 0, [CANNOT_PLAY]))
        self.js("setView('grid')")
        self.assertFalse(self.press("e", "KeyE"))

    def covers(self):
        """What covers the video."""
        return self.js("return ['loading', 'poster'].filter(id => !$('#' + id).hidden)")

    def spinner_after(self, milliseconds):
        """Whether the spinner can be seen after this time. Animations stand still in this window, so this moves their clock."""
        return self.js("const spinner = $('#loading i'); spinner.getAnimations().forEach(a => { a.currentTime = %d; });"
                       "return getComputedStyle(spinner).visibility === 'visible'" % milliseconds)

    def test_clip_that_waits_for_its_preview_shows_a_spinner_and_never_a_still_frame(self):
        self.write_program(self.program, '#!/bin/bash\nwhile [ ! -e "%s" ]; do sleep 0.05; done\nexec "%s" "$@"\n' % (self.folder / "go", self.real_program))
        shutil.copy(self.real_film, self.film)
        self.show_clip("one", 0)
        self.assertEqual([self.spinner_after(time) for time in (0, 300, 400)], [False, False, True])
        self.assertEqual((self.covers(), self.js("return $('#loading').textContent"), self.note()), (["loading"], "Preparing preview", []))
        self.js("window.posters = 0; new MutationObserver(() => posters += !$('#poster').hidden).observe($('#poster'), { attributes: true })")
        (self.folder / "go").touch()
        self.wait_until_it_plays()
        self.assertEqual(self.covers(), [])
        self.js("show(0)")  # The preview is ready now.
        self.wait_until_it_plays()
        self.assertEqual(self.js("return posters"), 0)

    def test_clip_that_cannot_play_shows_a_still_frame_in_place_of_the_spinner(self):
        self.show_clip("one", 1)
        self.wait_for_note(CANNOT_PLAY)
        self.assertEqual(self.covers(), ["poster"])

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
