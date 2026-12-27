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

def other_items_count(everything, judged, each):
    while (FOLDER / "hold").exists():
        (FOLDER / "reading").touch()
        time.sleep(0.01)
    return 0
"""

# The app's side of the page, in a window that nobody sees. It reads one command per line and answers with one line of JSON.
#   open PORT SECRET   load the page
#   show PROJECT       Resolve is ready and has this project open
#   timeline           the ID of the timeline that the check asks about, or null
#   list TIMELINE ID   the check has found this list of clips on this timeline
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
        case "timeline": answer(page.timeline ?? NSNull())
        case "list":
            let ids = part[1].split(separator: " ").map(String.init)
            page.compare(timeline: ids[0], listId: ids[1])
            answer(true)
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

    def edit(self, *clips):
        """Edit the timeline in Resolve. A clip is its name, or its name and what is not the usual about it."""
        clips = [(clip, {}) if isinstance(clip, str) else clip for clip in clips]
        film = lambda name: {"path": str(self.film)} if name == "a" else {"path": ""}
        self.write_at_once("clips.json", [{"id": name, **film(name), **rest} for name, rest in clips])

    def check(self):
        """What the app does every 2 seconds while it shows the clips."""
        timeline = self.tell("timeline")
        if timeline:
            status, answer = self.ask("/api/resolve?timeline=" + timeline, Cookie="secret=" + test_server.SECRET)
            self.assertEqual(status, 200, answer)
            self.tell("list %s %s" % (timeline, json.loads(answer)["list_id"]))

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
        self.assertEqual(self.js("return $('#counts').textContent"), "1 yes, 1 no, 4 undecided")
        self.assertEqual(self.js("return [...$('#bar').children].map(e => e.className.trim())"), ["yes", "", "no", "now", "", ""])

    def test_log_has_the_numbers_of_the_answers(self):
        self.show_clip("one", 0)
        self.js("decide('yes')")
        self.js("decide('no')")
        self.wait_for_clip("c")
        log = lambda: (self.folder / "log").read_text().splitlines()
        self.wait_until(lambda: log()[-1].endswith("page: place one timeline-of-one c 1 yes 1 no"), "The log does not have them")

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
        self.assertIn("It keeps 2 clips (0 yes, 2 skipped)", self.dialog()[2])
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
                self.tell("cover")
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
                self.tell("cover")
                self.tell("show one")
                self.wait_until(lambda: self.look()["clip"], "The clips are not shown")
                self.js("show(2)")
                if way == "message":
                    self.tell("cover")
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

    def test_check_asks_about_a_timeline_only_while_its_clips_are_shown(self):
        self.assertIsNone(self.tell("timeline"))
        self.show_clip("one", 0)
        self.assertEqual(self.tell("timeline"), "timeline-of-one")
        self.tell("cover")
        self.assertIsNone(self.tell("timeline"))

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
