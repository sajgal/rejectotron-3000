#!/usr/bin/env python3
"""Start the server the way the Mac app does, and as the terminal script, and send it requests. Resolve is not needed.

It also compiles and tries the two parts of the app that work without a window: the preview program and ResolveCheck.

Run: python3 test_server.py
"""
import ast
import http.client
import json
import os
import re
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import resolve_ops
from test_resolve import write_film

ROOT = Path(__file__).resolve().parent
SECRET = "5e" * 32
LONGEST_RUN = 30  # Seconds. A process that a test starts is stopped then, so a read from it always ends.
TIMELINE = "11111111-aaaa-bbbb-cccc-222222222222"

# A stand-in for Resolve. It has an empty original timeline and takes a second to create a clean one.
SLOW_RESOLVE = """
class Timeline:
    GetUniqueId = lambda self: "clean-1"
    GetName = lambda self: "Cut v1"

class Project:
    GetUniqueId = lambda self: "project-1"

def get_project():
    return Project()

def get_timeline(project, timeline_id):
    return Timeline()

def judged_items(timeline):
    return []

def timeline_base(timeline):
    return None

def every_item(timeline):
    return []

def other_items_count(everything, judged, each):
    return 0

def create_clean_timeline(project, original, rejected, remember, forget):
    import pathlib, time
    remember("Cut v1 (unfinished)")
    remember("Cut v1 (unfinished)", "clean-1")
    (pathlib.Path(__file__).parent.parent / "started").touch()
    time.sleep(1)
    forget("Cut v1 (unfinished)", "clean-1")
    return "clean-1", "Cut v1", {"c1": "n1"}
"""

# A stand-in for Resolve. Its open timeline has the clips in clips.json.
CLIPS_IN_RESOLVE = """
class Timeline:
    GetUniqueId = lambda self: "timeline-1"
    GetName = lambda self: "Cut"
    GetItemsByUniqueIds = lambda self, ids: [next((i for i in judged_items(self) if i["id"] == x), None) for x in ids]

class Project:
    GetUniqueId = lambda self: "project-1"
    GetName = lambda self: "Project"
    GetCurrentTimeline = lambda self: Timeline()

def get_project():
    return Project()

def all_timelines(project):
    return [Timeline()]

def get_timeline(project, timeline_id):
    return Timeline()

def judged_items(timeline):
    import json, pathlib
    return json.loads((pathlib.Path(__file__).parent.parent / "clips.json").read_text())

def connection_state():
    return {"state": "ready", "project": Project().GetUniqueId()}

function_check.require_on_timeline = lambda timeline: None

def timeline_base(timeline):
    return None

def clip_info(item, base):
    return {"name": item["id"], "start": 0, "seconds": 1, "speed": 100, "source": [10, 34], "fps": 24.0, **item}

def clip_place(item, base):
    return {k: clip_info(item, base)[k] for k in ("id", "start", "seconds", "speed", "source")}

def source_range(item):
    return clip_info(item, None)["source"]

def frame_strip(item):
    import base64
    if item.get("moving"):
        raise HalfEdited()
    picture = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
    return picture, {"width": 96, "height": 9, "columns": 6, "rows": 1, "cellWidth": 16, "cellHeight": 9}

def every_item(timeline):
    return []

def other_items_count(everything, judged, each):
    return 0
"""

# The objects of the two stand-ins below are like the ones of Resolve. dir() lists the functions of their kind. Any other name
# gives None, although hasattr says True. Each line of the file "missing" is a function that this Resolve does not have, such as
# "Timeline.MoveItems". Each look at the functions of an object adds its kind to the file "looks".
RESOLVE_OBJECT = """
import pathlib, resolve_ops
FOLDER = pathlib.Path(__file__).parent.parent

def missing(kind):
    path = FOLDER / "missing"
    names = path.read_text().split() if path.exists() else []
    return {name.split(".")[1] for name in names if name.startswith(kind + ".")}

class Object:
    def __getattribute__(self, name):
        own = object.__getattribute__
        return None if name[0].isupper() and name in missing(own(self, "kind")) else own(self, name)
    def __getattr__(self, name):
        if name[0].isupper():
            return None
        raise AttributeError(name)
    def __dir__(self):
        with (FOLDER / "looks").open("a") as file:
            file.write(self.kind + "\\n")
        return ["AnotherFunction"] + sorted(set(resolve_ops.REQUIRED_FUNCTIONS[self.kind]) - missing(self.kind))

class MediaPool(Object):
    kind = "MediaPool"
"""

# A stand-in for Resolve's own scripting module. The file "resolve" says what state Resolve is in.
SCRIPTING_MODULE = RESOLVE_OBJECT + """
def state():
    return (FOLDER / "resolve").read_text()

class Timeline(Object):
    kind = "Timeline"
    GetUniqueId = lambda self: "timeline-1"
    GetTrackCount = lambda self, kind: 0

class Project(Object):
    kind = "Project"
    GetUniqueId = lambda self: "project-1"
    GetMediaPool = lambda self: MediaPool()
    GetTimelineFromUniqueId = lambda self, timeline_id: None
    def GetCurrentTimeline(self):
        return Timeline() if state() == "timeline open" else None

class Manager(Object):
    kind = "ProjectManager"
    GetCurrentProject = lambda self: None if state() == "no project" else Project()

class Resolve(Object):
    kind = "Resolve"
    IsStudio = lambda self: state() != "free version"
    __dir__ = lambda self: [] if state() == "quitting" else Object.__dir__(self)
    def GetProjectManager(self):
        if state() == "quitting":
            return None()  # What a call on an object of a Resolve that has quit does.
        return Manager()

def scriptapp(name):
    return None if state() == "closed" else Resolve()
"""

# A stand-in for Resolve's own scripting module, with one open timeline. Unlike CLIPS_IN_RESOLVE, it runs the real resolve_ops.py.
# items.json holds ID -> start, end, first and last source frame, and speed. None stands for what Resolve answers in the middle
# of an edit, and an item without a start answers None to everything. A call without ops.LOCK fails, because only one thread at a
# time may use Resolve. While the file "trim" exists, still frames are made during an edit. Each call on an item takes as many
# seconds as the file "delay" says. While the file "stuck" exists, a call on the timeline does not end, and the file "asked" says
# that it began. timelines.json has the IDs of the timelines that can be found by their ID and of the ones that are listed, and
# the list is null while Resolve answers None. The first one is open. Each line of the file "projects" is the ID of the open
# project for one request of the manager, and the last line stays.
EDITED_TIMELINE = RESOLVE_OBJECT + """
import base64, json, time

def check_lock():
    if not resolve_ops.LOCK._is_owned():
        raise RuntimeError("Resolve was used without the lock")

def items():
    return {key: Item(key, *rest) for key, rest in json.loads((FOLDER / "items.json").read_text()).items()}

class Media(Object):
    kind = "MediaPoolItem"
    GetClipProperty = lambda self: {"File Path": "", "FPS": "24"}

class Graph(Object):
    kind = "Graph"

class Item(Object):
    kind = "TimelineItem"
    GetNodeGraph = lambda self: Graph()
    def __init__(self, *values):
        self.values = values
    def get(self, n):
        check_lock()
        time.sleep(float((FOLDER / "delay").read_text()))
        return self.values[n]
    GetUniqueId = lambda self: self.get(0)
    GetName = lambda self: "Clip"
    GetType = lambda self: None if self.get(1) is None else "video"
    GetMediaPoolItem = lambda self: Media()
    GetLinkedItems = lambda self: []
    GetStart = lambda self: self.get(1)
    GetEnd = lambda self: self.get(2)
    GetSourceStartFrame = lambda self: self.get(3)
    GetSourceEndFrame = lambda self: self.get(4)
    GetSpeed = lambda self: self.get(5) and {"Percentage": self.values[5]}
    def ExportThumbnails(self, frames, options):
        picture = json.dumps(self.values[3:5]).encode()
        if (FOLDER / "trim").exists():
            self.values = (*self.values[:4], self.values[4] - 1, self.values[5])
        layout = dict(width=60, height=10, columns=6, rows=1, cellWidth=10, cellHeight=10)
        return {"success": True, "data": base64.b64encode(picture).decode(), **layout}

def timelines():
    check_lock()
    return json.loads((FOLDER / "timelines.json").read_text())

class Timeline(Object):
    kind = "Timeline"
    def __init__(self, timeline_id):
        self.id = timeline_id
    GetUniqueId = lambda self: self.id
    GetName = lambda self: "Cut"
    GetSettings = lambda self: {"timelineFrameRate": "24"}
    GetStartFrame = lambda self: 1000
    GetTrackCount = lambda self, kind: 1 if kind == "video" else 0
    GetItemsByUniqueIds = lambda self, ids: [items().get(i) for i in ids]
    def GetItemListInTrack(self, kind, n):
        check_lock()
        while (FOLDER / "stuck").exists():
            (FOLDER / "asked").touch()
            time.sleep(0.01)
        return list(items().values())

class Project(Object):
    kind = "Project"
    GetMediaPool = lambda self: MediaPool()
    def __init__(self, project_id):
        self.id = project_id
    GetUniqueId = lambda self: self.id
    GetName = lambda self: "Project"
    GetCurrentTimeline = lambda self: Timeline(timelines()["found"][0]) if timelines()["found"] else None
    GetTimelineCount = lambda self: None if timelines()["listed"] is None else len(timelines()["listed"])
    GetTimelineByIndex = lambda self, n: Timeline(timelines()["listed"][n - 1])
    GetTimelineFromUniqueId = lambda self, timeline_id: Timeline(timeline_id) if timeline_id in timelines()["found"] else None

class Manager(Object):
    kind = "ProjectManager"
    def GetCurrentProject(self):
        first, *rest = (FOLDER / "projects").read_text().split()
        if rest:
            (FOLDER / "projects").write_text("\\n".join(rest))
        return Project(first)

class Resolve(Object):
    kind = "Resolve"
    IsStudio = lambda self: True
    GetProjectManager = lambda self: Manager()

def scriptapp(name):
    return Resolve()
"""

# A stand-in for the preview program. The film says what it does. It writes its arguments into the preview.
# Each run adds a line to "runs" next to the films.
PREVIEW_PROGRAM = """#!/bin/bash
film=$1 preview=${@: -1}
echo "start $(basename "$film")" >> "$(dirname "$film")/runs"
echo "$@" > "$preview"
echo "$@" > "$preview.sb-eb010713-DLmZGD"
case $(cat "$film") in
  slow) exec sleep 30 ;;
  crash) kill -TRAP $$ ;;
  code*) echo "a warning" >&2; echo "the reason" >&2; exit "$(sed 's/code //' "$film")" ;;
  late) sleep 1; echo film > "$film"; exit 3 ;;
  vanish) rm "$film"; exit 1 ;;
  once) echo film > "$film"; exit 1 ;;
esac
"""


def start_process(command, seconds=LONGEST_RUN + 5, **options):
    """A process that macOS ends after this time, also if the test that started it was cut off and cannot stop it any more."""
    # The alarm is set in the new process and stays when that becomes the command. A timer here would end with the test.
    return subprocess.Popen([str(part) for part in command], preexec_fn=lambda: signal.alarm(seconds), **options)


class LeftoverTest(unittest.TestCase):
    def test_process_ends_by_itself_if_its_test_is_cut_off(self):
        code = (
            "import sys, time, test_server\n"
            "child = test_server.start_process([sys.executable, '-c', 'import time; time.sleep(20)'], seconds=1)\n"
            "print(child.pid, flush=True)\n"
            "time.sleep(20)"
        )
        with subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True) as cut_off:
            child = int(cut_off.stdout.readline())
            cut_off.kill()
        os.kill(child, 0)  # It is still there, although its test is gone.
        deadline = time.monotonic() + 10
        with self.assertRaises(ProcessLookupError):
            while time.monotonic() < deadline:
                os.kill(child, 0)
                time.sleep(0.05)


class ServerTest(unittest.TestCase):
    """Each test gets its own copy of the code in one folder, laid out as in the app."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.code = self.folder / "app"
        self.code.mkdir()
        for name in ("select_tool.py", "resolve_ops.py", "index.html", "mac/__main__.py"):
            shutil.copy(ROOT / name, self.code)
        self.environment = dict(os.environ)
        self.data = self.folder / "support"
        self.previews = self.folder / "caches" / "previews"
        self.data.mkdir()  # Swift creates both folders before it starts Python.
        self.previews.mkdir(parents=True)
        self.program = self.folder / "make-preview"
        self.write_program(self.program, PREVIEW_PROGRAM)

    @staticmethod
    def write_program(path, text):
        path.write_text(text)
        path.chmod(0o755)

    def write_at_once(self, name, content):
        """Python may read the file at any time, so it must never see half of it."""
        new = self.folder / (name + ".new")
        new.write_text(json.dumps(content))
        new.replace(self.folder / name)

    def put_in_resolve(self, clips):
        with (self.code / "resolve_ops.py").open("a") as code:
            code.write(CLIPS_IN_RESOLVE)
        self.write_at_once("clips.json", clips)

    def lack(self, *names):
        """Resolve does not have these functions. RESOLVE_OBJECT describes the file."""
        (self.folder / "missing").write_text("\n".join(names))

    def wait_until(self, happened, message):
        deadline = time.monotonic() + 10
        while not happened():
            self.assertLess(time.monotonic(), deadline, message)
            time.sleep(0.02)

    def run_python(self, *arguments, **options):
        process = start_process(
            [sys.executable, "-B", *arguments],
            **options,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        too_long = threading.Event()

        def stop_at_limit():
            too_long.set()
            process.kill()

        limit = threading.Timer(LONGEST_RUN, stop_at_limit)
        limit.daemon = True
        limit.start()

        def stop():
            limit.cancel()
            process.kill()
            process.wait()
            for pipe in (process.stdin, process.stdout, process.stderr):
                pipe.close()
            if too_long.is_set():
                self.fail("The process still ran after %d seconds, so the test stopped it: %s" % (LONGEST_RUN, process.args))

        self.addCleanup(stop)
        return process

    def start_app(self, first_line=SECRET):
        arguments = ["--data", self.data, "--previews", self.previews, "--preview-program", self.program]
        process = self.run_python(self.code, *arguments, env=self.environment)
        process.stdin.write(first_line + "\n")
        process.stdin.flush()
        return process

    def ready_app(self):
        process = self.start_app()
        word, port = process.stdout.readline().split()
        self.assertEqual(word, "READY")
        self.port = int(port)
        return process

    def ask(self, path, body=None, **headers):
        """The status and body of the answer. Pass Cookie, Host or X_Select_Tool to send those headers."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": "localhost:%d" % self.port, **{k.replace("_", "-"): v for k, v in headers.items()}}
        connection.request("POST" if body else "GET", path, body and json.dumps(body), headers)
        response = connection.getresponse()
        answer = response.status, response.read()
        connection.close()
        return answer


class AppTest(ServerTest):
    cookie = "secret=" + SECRET

    def test_page_opens_with_the_secret(self):
        self.ready_app()
        status, page = self.ask("/", Cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertIn(b"<title>Rejectotron 3000</title>", page)

    def test_request_without_the_secret_is_refused_before_any_action(self):
        self.ready_app()
        decision = {"timeline": TIMELINE, "clip": "c1", "value": "no"}
        for cookie in ({}, {"Cookie": "secret="}, {"Cookie": "secret=" + "00" * 32}, {"Cookie": SECRET}):
            for path in ("/", "/api/session", "/preview.mp4?clip=c1", "/nothing"):
                self.assertEqual(self.ask(path, **cookie)[0], 403, (path, cookie))
            self.assertEqual(self.ask("/api/decision", decision, X_Select_Tool="1", **cookie)[0], 403, cookie)
        self.assertEqual(list(self.data.glob("*")), [])

    def test_secret_is_found_among_other_cookies(self):
        self.ready_app()
        self.assertEqual(self.ask("/", Cookie="a=b; %s; c=d" % self.cookie)[0], 200)

    def test_empty_first_line_stops_the_start(self):
        process = self.start_app(first_line="")
        output, errors = process.communicate(timeout=10)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(output, "")
        self.assertIn("did not send a secret", errors)

    def test_other_host_and_missing_header_are_refused(self):
        self.ready_app()
        self.assertEqual(self.ask("/", Cookie=self.cookie, Host="example.com")[0], 403)
        decision = {"timeline": TIMELINE, "clip": "c1", "value": "no"}
        self.assertEqual(self.ask("/api/decision", decision, Cookie=self.cookie)[0], 403)
        self.assertEqual(list(self.data.glob("*")), [])

    def test_body_of_a_refused_request_is_not_read_as_a_request(self):
        self.ready_app()
        hidden = "GET / HTTP/1.1\r\nHost: localhost:%d\r\nCookie: %s\r\n\r\n" % (self.port, self.cookie)
        head = "POST / HTTP/1.1\r\nHost: example.com\r\nContent-Length: %d\r\n\r\n" % len(hidden)
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as connection:
            connection.sendall((head + hidden).encode())
            answer = b""
            try:
                while part := connection.recv(65536):
                    answer += part
            except ConnectionResetError:
                pass
        self.assertNotIn(b"200 OK", answer)

    def test_decision_is_saved_in_the_folder_of_the_app(self):
        self.ready_app()
        body = {"timeline": TIMELINE, "clip": "c1", "value": "no"}
        self.assertEqual(self.ask("/api/decision", body, Cookie=self.cookie, X_Select_Tool="1")[0], 200)
        saved = json.loads((self.data / (TIMELINE + ".json")).read_text())
        self.assertEqual(saved, {"decisions": {"c1": "no"}})
        self.assertFalse((self.code / "data").exists())

    def test_setting_that_is_no_yes_or_no_is_refused(self):
        self.ready_app()
        for lut in ("on", None, 1):
            self.assertEqual(self.ask("/api/settings", {"lut": lut}, Cookie=self.cookie, X_Select_Tool="1")[0], 500, lut)
        self.assertEqual(list(self.data.glob("*")), [])

    def test_start_deletes_only_half_made_previews(self):
        for name in ("half.part", "half.part.sb-eb010713-DLmZGD", "whole.mp4"):
            (self.previews / name).touch()
        self.ready_app()
        self.assertEqual([f.name for f in self.previews.iterdir()], ["whole.mp4"])

    def test_python_exits_when_the_app_is_gone(self):
        process = self.ready_app()
        process.stdin.close()
        self.assertEqual(process.wait(timeout=5), 0)

    def start_creation(self):
        """An app that is in the middle of a creation."""
        with (self.code / "resolve_ops.py").open("a") as code:
            code.write(SLOW_RESOLVE)
        process = self.ready_app()
        (self.data / (TIMELINE + ".json")).write_text('{"decisions": {"c1": "yes", "c2": "no"}}')
        body = json.dumps({"timeline": TIMELINE, "clips": [], "others": 0})
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request("POST", "/api/create", body, {"Host": "localhost:%d" % self.port, "Cookie": self.cookie, "X-Select-Tool": "1"})
        self.addCleanup(connection.close)
        started = self.folder / "started"
        answered = lambda: select.select([connection.sock], [], [], 0)[0]
        self.wait_until(lambda: started.exists() or answered(), "The creation did not start, and the server gave no answer")
        if not started.exists():
            response = connection.getresponse()
            self.fail("The creation did not start. The server answered %d: %s" % (response.status, response.read().decode()))
        return process

    def unfinished(self):
        return json.loads((self.data / "unfinished timelines.json").read_text())

    def test_python_finishes_a_clean_timeline_before_it_exits(self):
        process = self.start_creation()
        process.stdin.close()
        self.assertEqual(process.wait(timeout=10), 0)
        self.assertEqual(json.loads((self.data / "clean-1.json").read_text()), {"decisions": {"n1": "yes"}})
        self.assertEqual(self.unfinished(), {})

    def test_ids_of_an_unfinished_timeline_are_left_if_python_stops(self):
        process = self.start_creation()
        process.kill()
        process.wait()
        self.assertEqual(self.unfinished(), {"clean-1": {"project": "project-1", "original": TIMELINE}})
        self.ready_app()
        answer = {"timeline": "clean-1", "answer": "keep"}
        self.assertEqual(self.ask("/api/unfinished", answer, Cookie=self.cookie, X_Select_Tool="1")[0], 200)
        self.assertEqual(self.unfinished(), {})

    def test_new_app_leaves_a_timeline_alone_that_the_old_one_still_creates(self):
        old = self.start_creation()
        self.ready_app()
        for answer in ("delete", "keep"):
            body = {"timeline": "clean-1", "answer": answer}
            status, error = self.ask("/api/unfinished", body, Cookie=self.cookie, X_Select_Tool="1")
            self.assertEqual(status, 409)
            self.assertIn(b"still being created", error)
        old.stdin.close()
        self.assertEqual(old.wait(timeout=10), 0)
        self.assertEqual(self.unfinished(), {})


class ResolveStateTest(ServerTest):
    """What Python answers to the check that the app makes every 2 seconds."""

    cookie = "secret=" + SECRET

    def setUp(self):
        super().setUp()
        (self.code / "DaVinciResolveScript.py").write_text(SCRIPTING_MODULE)
        self.set_resolve("closed")
        self.ready_app()

    def set_resolve(self, state):
        (self.folder / "resolve").write_text(state)

    def state(self):
        status, answer = self.ask("/api/resolve", Cookie=self.cookie)
        self.assertEqual(status, 200, answer)
        return json.loads(answer)

    def test_one_python_process_follows_resolve_through_a_restart(self):
        ready = {"state": "ready", "project": "project-1"}
        for resolve, answer in (
            ("closed", {"state": "not connected"}),
            ("no project", {"state": "no timeline"}),
            ("project open", {"state": "no timeline", "project": "project-1"}),
            ("timeline open", ready),
            ("quitting", {"state": "not connected"}),
            ("closed", {"state": "not connected"}),
            ("timeline open", ready),
            ("free version", {"state": "not studio"}),
        ):
            self.set_resolve(resolve)
            self.assertEqual(self.state(), answer, resolve)

    def test_missing_function_is_told_from_a_resolve_that_cannot_be_reached(self):
        self.set_resolve("no project")
        for name, before, after in (
            ("Resolve.IsStudio", "no timeline", "function missing"),
            ("ProjectManager.GetCurrentProject", "no timeline", "function missing"),
            ("Project.GetTimelineFromUniqueId", "no timeline", "no timeline"),  # Nobody can tell before a project is open.
        ):
            with self.subTest(name):
                self.ready_app()
                self.lack(name)
                self.assertEqual(self.state()["state"], after)
                self.lack()
                self.assertEqual(self.state()["state"], before)
        self.ready_app()
        self.set_resolve("project open")
        for name in ("Project.GetUniqueId", "Project.GetMediaPool", "MediaPool.DeleteTimelines"):
            with self.subTest(name):
                self.lack(name)
                self.assertEqual(self.state(), {"state": "function missing"})
        self.ready_app()  # This one has not looked at any function yet.
        self.set_resolve("quitting")  # Its objects list no function at all.
        self.assertEqual(self.state(), {"state": "not connected"})
        self.set_resolve("closed")
        self.assertEqual(self.state(), {"state": "not connected"})

    def test_free_version_is_not_called_incompatible(self):
        self.lack("ProjectManager.GetCurrentProject", "Project.GetUniqueId")
        self.set_resolve("free version")
        self.assertEqual(self.state(), {"state": "not studio"})

    def test_request_during_a_quit_says_that_resolve_cannot_be_reached(self):
        self.set_resolve("quitting")
        status, answer = self.ask("/api/session", Cookie=self.cookie)
        self.assertEqual(status, 409)
        self.assertIn(b"Can't reach DaVinci Resolve", answer)

    def test_quit_before_a_creation_has_changed_anything_says_that_resolve_closed(self):
        self.set_resolve("timeline open")
        with (self.code / "resolve_ops.py").open("a") as code:
            code.write("\ndef get_timeline(project, timeline_id):\n    return None()  # Resolve quits during this call.\n")
        self.ready_app()
        body = {"timeline": TIMELINE, "clips": [], "others": 0}
        status, answer = self.ask("/api/create", body, Cookie=self.cookie, X_Select_Tool="1")
        self.assertEqual(status, 409)
        self.assertIn(b"Resolve closed before the clean timeline was finished", answer)

    def test_timeline_that_is_gone_can_be_told_from_other_errors(self):
        self.set_resolve("timeline open")
        self.assertEqual(self.ask("/api/session?timeline=gone", Cookie=self.cookie)[0], 404)


class EditedTimelineTest(ServerTest):
    """Each test has the timeline of EDITED_TIMELINE."""

    cookie = "secret=" + SECRET
    A, B, C = [1000, 1048, 0, 48, 100], [1048, 1072, 60, 84, 100], [1072, 1120, 20, 68, 100]

    def setUp(self):
        super().setUp()
        (self.code / "DaVinciResolveScript.py").write_text(EDITED_TIMELINE)
        self.delay(0)
        self.open_projects("project-1")
        self.have_timelines("timeline-1")
        self.edit(a=self.A, b=self.B, c=self.C)
        self.ready_app()

    def edit(self, **items):
        self.write_at_once("items.json", items)

    def open_projects(self, *projects):
        (self.folder / "projects").write_text("\n".join(projects))

    def have_timelines(self, *found, listed=()):
        """The first timeline is open. "Listed" is for a list that differs from what Resolve finds by its ID."""
        self.write_at_once("timelines.json", {"found": found, "listed": found if listed == () else listed})

    def delay(self, seconds):
        (self.folder / "delay").write_text(str(seconds))

    def get(self, path):
        status, answer = self.ask(path, Cookie=self.cookie)
        self.assertEqual(status, 200, answer)
        return json.loads(answer)

    def check(self):
        """What the check that the app makes every 2 seconds says. The app remembers a timeline in each of two projects."""
        return self.get("/api/resolve?timelines=project-1:timeline-1,project-2:timeline-2")

    def decide(self, clip, value):
        body = {"timeline": "timeline-1", "clip": clip, "value": value}
        self.assertEqual(self.ask("/api/decision", body, Cookie=self.cookie, X_Select_Tool="1")[0], 200)


class TimelineEditTest(EditedTimelineTest):
    """What Python answers about a timeline that is edited in Resolve."""

    def test_check_names_the_same_list_until_a_clip_changes(self):
        shown = self.get("/api/session")["list_id"]
        self.assertEqual(self.check(), {"state": "ready", "project": "project-1", "timeline": "timeline-1", "list_id": shown})
        a, b, c = self.A, self.B, self.C
        for what, items in {
            "a clip was removed": dict(a=a, c=c),
            "a clip was added": dict(a=a, b=b, c=c, d=[1200, 1224, 0, 24, 100]),
            "a clip has another ID": dict(a=a, x=b, c=c),
            "a clip was moved": dict(a=a, b=b, c=[1080, 1128, 20, 68, 100]),
            "a clip was made shorter": dict(a=a, b=b, c=[1072, 1119, 20, 68, 100]),
            "a clip shows another part of its file": dict(a=a, b=b, c=[1072, 1120, 21, 69, 100]),
            "a clip has another speed": dict(a=a, b=b, c=[1072, 1120, 20, 68, -100]),
        }.items():
            with self.subTest(what):
                self.edit(**items)
                changed = self.check()["list_id"]
                self.assertNotEqual(changed, shown)
                self.assertEqual(self.get("/api/clips?timeline=timeline-1")["list_id"], changed)
        self.edit(a=a, b=b, c=c)
        self.assertEqual(self.check()["list_id"], shown)

    def test_new_list_has_the_saved_decisions_of_its_clips(self):
        self.decide("a", "yes")
        self.decide("b", "no")
        self.edit(a=self.A, c=self.C)
        shown = self.get("/api/clips?timeline=timeline-1")
        self.assertEqual([(clip["id"], clip["start"], clip["source"]) for clip in shown["clips"]], [("a", 0, [0, 48]), ("c", 72, [20, 68])])
        self.assertEqual((shown["decisions"], shown["others"]), ({"a": "yes"}, 0))
        self.edit(a=self.A, b=self.B, c=self.C)  # An undo brings the clip back with its ID.
        self.assertEqual(self.get("/api/clips?timeline=timeline-1")["decisions"], {"a": "yes", "b": "no"})

    def test_list_that_is_read_in_the_middle_of_an_edit_is_not_used(self):
        for clip in ([1048, 1072, None, None, 100], [None] * 5):
            with self.subTest(clip):
                self.edit(a=self.A, b=clip)
                self.assertEqual(self.check(), {"state": "ready", "project": "project-1"})
                self.assertEqual(self.ask("/api/clips?timeline=timeline-1", Cookie=self.cookie)[0], 409)

    def test_check_reads_the_remembered_timeline_of_the_open_project(self):
        self.have_timelines("other", "timeline-1", "timeline-2")
        for project, timeline in (("project-2", "timeline-2"), ("project-1", "timeline-1")):
            self.open_projects(project)
            answer = self.check()
            self.assertEqual((answer["project"], answer["timeline"]), (project, timeline))
            self.assertIn("list_id", answer)
        self.open_projects("project-3")
        self.assertEqual(self.check(), {"state": "ready", "project": "project-3"})

    def test_functions_of_timelines_and_clips_are_checked_once_there_is_a_clip(self):
        for name in ("Timeline.MoveItems", "Timeline.GetTrackCount", "TimelineItem.GetType", "TimelineItem.GetMediaPoolItem", "TimelineItem.GetCDL",
                     "MediaPoolItem.GetClipProperty", "Graph.GetLUT"):
            with self.subTest(name):
                self.ready_app()
                self.lack(name)
                self.assertEqual(self.check(), {"state": "function missing"})
                if not name.startswith("Timeline."):
                    self.edit()  # Without a clip, nobody can tell.
                    self.assertEqual(self.check()["state"], "ready")
                    self.edit(a=self.A)
                    self.assertEqual(self.check(), {"state": "function missing"})
                self.lack()
                self.assertEqual(self.check()["state"], "ready")

    def test_functions_are_checked_on_the_remembered_timeline_if_the_open_one_has_no_clips(self):
        with (self.code / "DaVinciResolveScript.py").open("a") as code:
            code.write("\nTimeline.GetItemListInTrack = lambda self, kind, n: list(items().values()) if self.id == 'timeline-1' else []\n")
        self.ready_app()
        self.lack("TimelineItem.GetCDL")
        self.have_timelines("empty", "timeline-2", "timeline-1")
        self.open_projects("project-2")
        self.assertEqual(self.check()["state"], "ready")
        self.open_projects("project-1")
        self.assertEqual(self.check(), {"state": "function missing"})

    def test_title_or_transition_may_have_fewer_functions_than_a_clip(self):
        with (self.code / "DaVinciResolveScript.py").open("a") as code:
            code.write("""
class Title(Item):
    GetType = lambda self: "generator"
    __dir__ = lambda self: ["GetType", "GetUniqueId", "GetStart", "GetEnd"]
all_items = items
items = lambda: {key: Title(*item.values) if key == "title" else item for key, item in all_items().items()}
""")
        self.ready_app()
        self.edit(title=self.A)
        self.assertEqual(self.check()["state"], "ready")
        self.edit(title=self.A, b=self.B)
        self.assertEqual(self.check()["state"], "ready")
        self.lack("TimelineItem.GetCDL")
        self.ready_app()
        self.assertEqual(self.check(), {"state": "function missing"})

    def test_functions_are_checked_once_for_each_running_resolve(self):
        def looks(process):
            (self.folder / "looks").write_text("")
            self.get("/api/resolve?timelines=project-1:timeline-1&process=%d" % process)
            return sorted((self.folder / "looks").read_text().split())

        kinds = ["Graph", "MediaPool", "MediaPoolItem", "Project", "ProjectManager", "Resolve", "Timeline", "TimelineItem"]
        self.assertEqual(looks(7), kinds)
        self.assertEqual(looks(7), [])
        self.assertEqual(looks(8), kinds)
        self.assertEqual(looks(8), [])

    def test_check_says_that_the_timeline_was_deleted_until_an_undo(self):
        shown = self.check()
        self.have_timelines("other")
        self.assertEqual(self.check(), {"state": "ready", "project": "project-1", "timeline": "timeline-1", "deleted": True})
        self.have_timelines()
        self.assertEqual(self.check(), {"state": "no timeline", "project": "project-1", "timeline": "timeline-1", "deleted": True})
        self.have_timelines("other", "timeline-1")
        self.assertEqual(self.check(), shown)

    def test_timeline_is_not_called_deleted_while_resolve_switches_projects(self):
        ready = {"state": "ready", "project": "project-1"}
        self.have_timelines("other", listed=None)
        self.assertEqual(self.check(), ready)
        self.have_timelines("other", listed=["other", "timeline-1"])
        self.assertEqual(self.check(), ready)
        self.have_timelines("other")
        for projects in (["project-1", "project-2"], ["project-1", "project-1", "project-2"]):
            self.open_projects(*projects)
            self.assertEqual(self.check(), ready)

    def strip(self, key):
        """The key of the still frames that Python made, and their picture, which here is the source range."""
        layout = self.get("/api/strip?timeline=timeline-1&clip=" + key)
        status, picture = self.ask("/strip.jpg?clip=" + layout["key"], Cookie=self.cookie)
        self.assertEqual(status, 200)
        return layout["key"], json.loads(picture)

    def test_still_frames_belong_to_a_clip_and_its_source_range(self):
        self.get("/api/session")
        self.assertEqual(self.strip("a:0-48"), ("a:0-48", [0, 48]))
        self.edit(a=[1000, 1040, 0, 40, 100])
        # The page still has the list from before the edit, so it gets the frames of the old range.
        self.assertEqual(self.strip("a:0-48"), ("a:0-48", [0, 48]))
        self.assertEqual(self.strip("a:0-40"), ("a:0-40", [0, 40]))

    def test_still_frames_of_an_edited_clip_are_not_kept_for_its_old_range(self):
        self.get("/api/session")
        self.edit(a=[1000, 1040, 0, 40, 100])
        self.assertEqual(self.strip("a:0-48"), ("a:0-40", [0, 40]))
        self.edit(a=self.A)
        self.assertEqual(self.strip("a:0-48"), ("a:0-48", [0, 48]))

    def test_still_frames_that_are_made_during_an_edit_are_not_kept(self):
        self.get("/api/session")
        (self.folder / "trim").touch()
        self.assertEqual(self.ask("/api/strip?timeline=timeline-1&clip=a:0-48", Cookie=self.cookie)[0], 409)
        (self.folder / "trim").unlink()
        self.assertEqual(self.strip("a:0-48"), ("a:0-48", [0, 48]))

    def in_background(self, action):
        thread = threading.Thread(target=action, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        return thread

    def check_that_still_frames_do_not_wait_for(self, path):
        """This takes seconds, so each path has its own case. test_all.py can then run them at the same time."""
        self.edit(**{"clip%d" % n: [1000 + n * 24, 1024 + n * 24, 0, 24, 100] for n in range(200)})
        self.delay(0.002)
        reading = self.in_background(lambda: self.get(path))
        time.sleep(0.6)  # Long enough to be past the list of the clips.
        started = time.monotonic()
        self.strip("clip4:0-24")
        self.assertLess(time.monotonic() - started, 0.7)
        self.assertTrue(reading.is_alive(), "Reading the clips was too fast for this test")

    def test_still_frames_do_not_wait_for_the_check_of_a_long_timeline(self):
        self.check_that_still_frames_do_not_wait_for("/api/resolve?timelines=project-1:timeline-1")

    def test_still_frames_do_not_wait_for_the_update_of_a_long_timeline(self):
        self.check_that_still_frames_do_not_wait_for("/api/clips?timeline=timeline-1")

    def test_decisions_and_previews_do_not_wait_while_a_call_to_resolve_hangs(self):
        self.get("/api/session")
        (self.folder / "stuck").touch()
        self.addCleanup((self.folder / "stuck").unlink, missing_ok=True)
        check = self.in_background(self.check)
        self.wait_until((self.folder / "asked").exists, "The check did not reach Resolve")
        started = time.monotonic()
        self.decide("a", "no")
        self.get("/api/previews?want=a:0-48")
        self.assertLess(time.monotonic() - started, 1)
        self.assertTrue(check.is_alive())
        (self.folder / "stuck").unlink()


class PreviewTest(ServerTest):
    cookie = "secret=" + SECRET

    def open_clips(self, **films):
        """Start the app on a timeline with these clips. Each has a film with this text, or none if the text is None."""
        self.films = self.folder / "films"
        self.films.mkdir()
        for name, text in films.items():
            if text is not None:
                (self.films / name).write_text(text)
        self.start_with([{"id": name, "path": str(self.films / name)} for name in films])

    def start_with(self, clips):
        self.put_in_resolve(clips)
        self.process = self.ready_app()
        status, answer = self.ask("/api/session", Cookie=self.cookie)
        self.assertEqual(status, 200, answer)

    def want(self, *clips):
        """The state of the first clip. The app makes the previews in this order."""
        status, answer = self.ask("/api/previews?want=" + ",".join(clip + ":10-34" for clip in clips), Cookie=self.cookie)
        self.assertEqual(status, 200, answer)
        return json.loads(answer)

    def finished(self, *clips):
        """The state of the first clip once its preview is ready or has failed."""
        self.wait_until(lambda: self.want(*clips)["state"] != "working", "The preview did not end")
        return self.want(*clips)

    def preview(self, clip):
        return self.ask("/preview.mp4?clip=%s:10-34" % clip, Cookie=self.cookie)

    def runs(self):
        path = self.films / "runs"
        return path.read_text().split("\n")[:-1] if path.exists() else []

    def files(self):
        return sorted(f.suffix for f in self.previews.iterdir())

    def test_app_makes_previews_with_its_own_program_and_never_with_ffmpeg(self):
        self.write_program(self.folder / "ffmpeg", "#!/bin/bash\ntouch %s/used-ffmpeg" % self.folder)
        self.environment["PATH"] = "%s:%s" % (self.folder, self.environment["PATH"])
        self.open_clips(a="film")
        self.assertEqual(self.finished("a"), {"state": "ready"})
        status, content = self.preview("a")
        self.assertEqual(status, 200)
        film, first, frames, rate, _ = content.decode().split()
        self.assertEqual((film, first, frames, float(rate)), (str(self.films / "a"), "10", "24", 24.0))
        self.assertFalse((self.folder / "used-ffmpeg").exists())

    def test_preview_leaves_no_other_file_behind(self):
        self.open_clips(a="film")
        self.finished("a")
        self.assertEqual(self.files(), [".mp4"])

    def test_previews_are_made_one_at_a_time_in_the_order_of_the_page(self):
        self.open_clips(a="film", b="film", c="film")
        self.want("c", "a", "b")
        self.wait_until(lambda: self.files() == [".mp4"] * 3, "The previews were not made")
        self.assertEqual(self.runs(), ["start c", "start a", "start b"])

    def test_program_stops_when_its_preview_is_no_longer_wanted(self):
        self.open_clips(a="slow", b="film")
        self.want("a")
        self.wait_until(self.runs, "The preview did not start")
        self.assertEqual(self.finished("b"), {"state": "ready"})
        self.assertEqual(self.files(), [".mp4"])
        # The stopped preview did not fail, so it starts again when the page asks for it.
        self.assertEqual(self.want("a"), {"state": "working"})
        self.wait_until(lambda: self.runs() == ["start a", "start b", "start a"], "The preview did not start again")

    def test_program_stops_with_the_app(self):
        self.open_clips(a="slow")
        self.want("a")
        self.wait_until(self.runs, "The preview did not start")
        running = lambda: subprocess.run(["pgrep", "-P", str(self.process.pid)], capture_output=True, text=True).stdout.split()
        program = running()[0]
        self.process.stdin.close()
        self.assertEqual(self.process.wait(timeout=5), 0)
        gone = lambda: subprocess.run(["ps", "-o", "stat=", "-p", program], capture_output=True, text=True).stdout.strip() in ("", "Z")
        self.wait_until(gone, "The preview program still runs")

    def test_exit_code_gives_the_reason_of_a_failure(self):
        self.open_clips(a="code 1", b="code 3", c="code 4", d="code 5", e="code 7", gone=None)
        reasons = {name: self.finished(name) for name in ("a", "b", "c", "d", "e")}
        self.assertEqual({name: answer["reason"] for name, answer in reasons.items()}, {
            "a": "other", "b": "access refused", "c": "raw extension off", "d": "raw player missing", "e": "other",
        })
        self.assertEqual({(answer["state"], answer["error"]) for answer in reasons.values()}, {("failed", "the reason")})
        self.assertEqual(self.finished("gone")["reason"], "offline")
        self.assertEqual(self.files(), [])

    def test_crash_of_the_program_is_a_failure_and_later_clips_are_still_made(self):
        self.open_clips(a="crash", b="film")
        self.assertEqual(self.finished("a", "b")["reason"], "other")
        self.wait_until(lambda: self.files() == [".mp4"], "The second preview was not made")
        self.assertEqual(self.runs(), ["start a", "start a", "start b"])

    def test_only_a_failure_without_a_known_reason_is_tried_once_more(self):
        self.open_clips(a="code 1", b="code 3", c="code 4", d="code 5")
        for name in ("a", "b", "c", "d"):
            self.finished(name)
        self.assertEqual(self.runs(), ["start a", "start a", "start b", "start c", "start d"])

    def test_failure_that_does_not_happen_again_is_never_shown(self):
        self.open_clips(a="once")
        self.assertEqual(self.finished("a"), {"state": "ready"})
        self.assertEqual(self.runs(), ["start a", "start a"])
        for preview in self.previews.iterdir():
            preview.unlink()
        (self.films / "a").write_text("once")
        self.assertEqual(self.finished("a"), {"state": "ready"})

    def check_again(self):
        self.assertEqual(self.ask("/api/previews/check", {"all": True}, Cookie=self.cookie, X_Select_Tool="1")[0], 200)

    def test_what_the_user_can_fix_in_macos_is_checked_again_when_the_app_asks(self):
        fixable = {"b": "access refused", "c": "raw extension off", "d": "raw player missing"}
        self.open_clips(a="code 1", b="code 3", c="code 4", d="code 5")
        for name in ("a", "b", "c", "d"):
            self.finished(name)
            (self.films / name).write_text("film")
        for name, reason in fixable.items():
            self.assertEqual(self.want(name)["reason"], reason, "It was checked again too early")
        self.check_again()
        for name in fixable:
            self.assertEqual(self.finished(name), {"state": "ready"})
        self.assertEqual(self.want("a")["reason"], "other")

    def test_failure_of_a_run_that_started_before_the_check_is_not_kept(self):
        self.open_clips(a="late")
        self.want("a")
        self.wait_until(self.runs, "The preview did not start")
        self.check_again()
        self.assertEqual(self.finished("a"), {"state": "ready"})

    def test_missing_file_is_made_once_it_is_back(self):
        self.open_clips(gone=None)
        self.assertEqual(self.finished("gone")["reason"], "offline")
        (self.films / "gone").write_text("film")
        self.assertEqual(self.finished("gone"), {"state": "ready"})

    def test_still_frames_of_a_missing_file_are_made_again_once_it_is_back(self):
        """Resolve gives pictures that say "Media Offline" while the file is missing."""
        self.open_clips(gone=None)
        sheet = lambda: json.loads(self.ask("/api/strip?timeline=timeline-1&clip=gone:10-34", Cookie=self.cookie)[1])
        first = sheet()
        self.assertTrue(first["offline"])
        self.assertEqual(sheet(), first)
        (self.films / "gone").write_text("film")
        second = sheet()
        self.assertFalse(second["offline"])
        self.assertNotEqual(second["made"], first["made"])
        self.assertEqual(sheet(), second)

    def test_file_that_disappears_during_its_preview_is_offline(self):
        self.open_clips(a="vanish")
        self.assertEqual(self.finished("a")["reason"], "offline")

    def test_clip_without_a_file_is_not_called_offline(self):
        self.start_with([{"id": "title", "path": ""}])
        self.assertEqual(self.finished("title")["reason"], "other")

    def test_missing_program_is_a_failure_and_later_clips_are_still_tried(self):
        self.program.unlink()
        self.open_clips(a="film", b="film")
        self.assertEqual(self.finished("a")["reason"], "other")
        self.assertEqual(self.finished("b")["reason"], "other")

    def test_oldest_previews_go_first_above_five_gigabytes(self):
        for age, name in enumerate(("new", "middle", "old")):
            path = self.previews / (name + ".mp4")
            path.touch()
            os.truncate(path, 2 * 1024 ** 3)  # Takes no space on the disk.
            os.utime(path, (time.time() - 100 * (age + 1),) * 2)
        self.open_clips(a="film")
        self.assertEqual(self.finished("a"), {"state": "ready"})
        self.wait_until(lambda: not (self.previews / "old.mp4").exists(), "The oldest preview is still there")
        self.assertTrue((self.previews / "new.mp4").exists())
        self.assertTrue((self.previews / "middle.mp4").exists())

    def test_preview_that_disappeared_is_made_again(self):
        self.open_clips(a="film")
        self.finished("a")
        shutil.rmtree(self.previews)
        self.assertEqual(self.preview("a")[0], 404)
        self.assertEqual(self.want("a"), {"state": "working"})
        self.assertEqual(self.finished("a"), {"state": "ready"})
        self.assertEqual(self.preview("a")[0], 200)

    def test_delete_previews_stops_the_running_one_and_keeps_the_decisions(self):
        self.open_clips(a="film", b="slow", c="film")
        body = {"timeline": TIMELINE, "clip": "a", "value": "no"}
        self.assertEqual(self.ask("/api/decision", body, Cookie=self.cookie, X_Select_Tool="1")[0], 200)
        self.finished("a", "b", "c")
        self.wait_until(lambda: self.runs() == ["start a", "start b"], "The second preview did not start")
        self.assertEqual(self.ask("/api/previews/delete", {"all": True}, Cookie=self.cookie, X_Select_Tool="1")[0], 200)
        self.assertEqual(self.files(), [])
        self.assertEqual(json.loads((self.data / (TIMELINE + ".json")).read_text()), {"decisions": {"a": "no"}})
        self.assertEqual(self.finished("a"), {"state": "ready"})
        self.assertEqual(self.runs(), ["start a", "start b", "start a"])


class PreviewProgramTest(unittest.TestCase):
    """The Swift program itself, on generated films. macOS has to have the Command Line Tools."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name).resolve()
        cls.program = cls.folder / "make-preview"
        source = ROOT / "mac" / "preview" / "main.swift"
        subprocess.run(["swiftc", "-swift-version", "6", "-target", "arm64-apple-macos15.0", source, "-o", cls.program], check=True)
        cls.film = cls.folder / "film.mov"
        write_film(cls.film, width=1280, height=720, frames=48)

    def run_program(self, film, first=0, frames=24, rate=24.0, deny=None):
        """The exit code, the last line of the errors and the path of the preview. Deny is a sandbox rule."""
        preview = self.folder / (self.id() + ".part")
        command = [self.program, film, first, frames, rate, preview]
        if deny:
            command = ["sandbox-exec", "-p", "(version 1) (allow default) (deny %s)" % deny, *command]
        done = subprocess.run([str(part) for part in command], capture_output=True, text=True, timeout=60)
        return done.returncode, (done.stderr.strip().splitlines() or [""])[-1], preview

    def test_preview_is_small_h264_with_aac_and_has_the_length_of_the_range(self):
        code, error, preview = self.run_program(self.film, first=12, frames=24)
        self.assertEqual((code, error), (0, ""))
        content = preview.read_bytes()
        self.assertIn(b"avc1", content)
        self.assertIn(b"mp4a", content)
        # The picture size follows 24 bytes after "avc1", and the movie header holds its time scale and length.
        place = content.index(b"avc1", content.index(b"stsd")) + 4 + 24
        self.assertEqual(struct.unpack(">HH", content[place : place + 4]), (960, 540))
        place = content.index(b"mvhd") + 4 + 12
        scale, length = struct.unpack(">II", content[place : place + 8])
        self.assertAlmostEqual(length / scale, 1.0, places=2)

    def test_file_that_is_no_film_gives_code_1(self):
        text = self.folder / "text.mov"
        text.write_text("no film")
        code, error, preview = self.run_program(text)
        self.assertEqual(code, 1)
        self.assertTrue(error)

    def test_range_after_the_end_gives_code_1(self):
        self.assertEqual(self.run_program(self.film, first=4800)[0], 1)

    def test_refused_access_gives_code_3_and_a_file_permission_gives_code_1(self):
        rule = '(literal "%s")' % self.film
        self.assertEqual(self.run_program(self.film, deny="file-read-data " + rule)[0], 3)
        locked = self.folder / "locked.mov"
        locked.touch()
        locked.chmod(0)
        self.assertEqual(self.run_program(locked)[0], 1)

    def test_program_ends_if_the_python_that_started_it_crashes(self):
        film = self.folder / "endless.mov"
        os.mkfifo(film)  # Nobody writes to it, so the program would wait for ever.
        command = [str(part) for part in (self.program, film, 0, 24, 24.0, self.folder / "endless.part")]
        code = "import subprocess, sys, time; print(subprocess.Popen(sys.argv[1:]).pid, flush=True); time.sleep(20)"
        with start_process([sys.executable, "-c", code, *command], stdout=subprocess.PIPE, text=True) as python:
            program = int(python.stdout.readline())
            time.sleep(1)  # Time in which the program starts and opens the film.
            os.kill(program, 0)
            crashes = self.crash_reports()
            python.kill()
        deadline = time.monotonic() + 5
        with self.assertRaises(ProcessLookupError, msg="The program still runs"):
            while time.monotonic() < deadline:
                os.kill(program, 0)
                time.sleep(0.05)
            os.kill(program, signal.SIGKILL)
        time.sleep(2)  # macOS writes a report shortly after a crash.
        self.assertEqual(self.crash_reports(), crashes, "The program did not end in order")

    @staticmethod
    def crash_reports():
        return sorted(p.name for p in (Path.home() / "Library/Logs/DiagnosticReports").glob("make-preview*"))

    def test_raw_film_without_the_player_gives_code_5(self):
        film = self.folder / "film.braw"
        film.write_text("no film")
        # Without this service, macOS finds no app at all.
        without_player = 'mach-lookup (global-name "com.apple.lsd.mapdb")'
        self.assertEqual(self.run_program(film, deny=without_player)[0], 5)


# Reads one check per line: seconds, version, process, age of the process, answer of Python, project, "deleted" if the timeline was.
# A line with "forget" stands for a click on "Show the open timeline".
# Prints the case and its message, or "keep" if the window should stay as it is.
CHECK_PROGRAM = """
import Foundation

var check = ResolveCheck()
while let line = readLine() {
    let part = line.components(separatedBy: "|")
    if line == "forget" {
        check.forgetTimeline()
        continue
    }
    let process = part[2] == "" ? nil : ResolveProcess(id: Int32(part[2])!, age: Double(part[3])!)
    let answer = part[4] == "" ? nil : ResolveAnswer(state: .init(rawValue: part[4])!, project: part[5] == "" ? nil : part[5], deleted: part[6] == "deleted")
    guard let found = check.next(version: part[1] == "" ? nil : part[1], process: process, answer: answer, now: Double(part[0])!) else {
        print("keep")
        continue
    }
    guard let message = found.message else {
        print(found)
        continue
    }
    print(([message.title, message.text] + message.steps + [message.note, message.button?.rawValue, message.ending]).compactMap { $0 }.joined(separator: "|"))
}
"""


class ResolveCheckTest(unittest.TestCase):
    """How the app chooses what the window shows. The texts are from sections 2 and 3 of the specification, issue 27."""

    NOT_INSTALLED = (
        "DaVinci Resolve Studio is not installed|Rejectotron 3000 needs version 21.2.2 or later of Resolve Studio. "
        "The free version does not work.|Open the download page"
    )
    TOO_OLD = "Update DaVinci Resolve|You have version %s. Rejectotron 3000 needs version 21.2.2 or later.|Open the download page"
    CLOSED = "DaVinci Resolve is closed|Open Resolve, then open your project and its timeline.|Open Resolve"
    STARTING = "Waiting for DaVinci Resolve|Resolve is starting. This can take a minute."
    NO_CONNECTION = (
        "Resolve does not let Rejectotron 3000 connect|Change one setting in Resolve:|Open DaVinci Resolve > Preferences.|"
        'Go to System > General.|Set "External scripting using" to Local, then click Save.|'
        "If the setting is not there, you may have the free version. Rejectotron 3000 needs Resolve Studio.|Show Resolve"
    )
    NO_TIMELINE = (
        "Open a timeline in Resolve|Open your project, then double-click the timeline you want to go through.|Show Resolve"
    )
    ENDING = "|Your clips appear here when Resolve is ready."
    READY = 'ready(project: "p1")'
    DELETED = (  # From section 5.
        "This timeline was deleted in Resolve|Your decisions are saved. If you undo the deletion, your clips come back here.|"
        "Show the open timeline"
    )

    INCOMPATIBLE = "Rejectotron 3000 does not work with Resolve %s yet|Your decisions are saved.|Check for Updates"

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.program = Path(folder.name) / "check"
        main = Path(folder.name) / "main.swift"
        main.write_text(CHECK_PROGRAM)
        source = ROOT / "mac" / "app" / "ResolveCheck.swift"
        target = ["-swift-version", "6", "-target", "arm64-apple-macos15.0"]
        subprocess.run(["swiftc", *target, source, main, "-o", cls.program], check=True)

    def check(self, *steps):
        """Each step is the time, what the app finds, and what the window should show then."""
        lines = []
        for now, found, _ in steps:
            if found == self.click:
                lines.append("forget")
                continue
            found = {"version": "21.2.2", "process": 7, "age": 100, "answer": "", "project": "", "deleted": "", **found}
            lines.append("|".join(str(found[k]) for k in ("version", "process", "age", "answer", "project", "deleted")))
            lines[-1] = "%s|%s" % (now, lines[-1])
        done = subprocess.run([self.program], input="\n".join(lines), capture_output=True, text=True, check=True)
        without_ending = (self.DELETED, self.INCOMPATIBLE.split("%s")[1])
        self.assertEqual(done.stdout.splitlines(), [shown + self.ENDING if "|" in shown and not shown.endswith(without_ending) else shown for _, _, shown in steps if shown])

    ready = {"answer": "ready", "project": "p1"}
    refused = {"answer": "not connected"}
    empty = {"answer": "no timeline"}
    closed = {"process": ""}
    deleted = {**ready, "deleted": "deleted"}
    only_one_deleted = {**empty, "project": "p1", "deleted": "deleted"}
    click = "Show the open timeline"

    def test_first_case_that_applies_is_shown(self):
        self.check(
            (0, {"version": "", **self.closed}, self.NOT_INSTALLED),
            (2, {"version": "21.1", **self.closed}, self.TOO_OLD % "21.1"),
            (4, {"version": "21.1", **self.ready}, self.TOO_OLD % "21.1"),
            (6, self.closed, self.CLOSED),
            (8, {"age": 59, **self.refused}, self.STARTING),
            (10, {"age": 60, **self.refused}, self.NO_CONNECTION),
            (12, {"age": 5, "answer": "not studio"}, self.NO_CONNECTION),
            (14, self.empty, self.NO_TIMELINE),
            (16, self.ready, self.READY),
        )

    def test_versions_are_compared_by_their_numbers(self):
        old, new = ("9.9.9", "20.3.2", "21.2", "21.2.1"), ("21.2.2", "21.2.10", "21.10", "22")
        self.check(*[(0, {"version": v, **self.closed}, self.TOO_OLD % v) for v in old])
        self.check(*[(0, {"version": v, **self.closed}, self.CLOSED) for v in new])

    def test_window_stays_as_it_is_until_python_answers(self):
        self.check((0, {}, "keep"))

    def test_clips_stay_for_10_seconds_after_the_last_timeline(self):
        self.check(
            (0, self.ready, self.READY),
            (4, self.ready, self.READY),
            (8, self.empty, "keep"),
            (13.9, self.refused, "keep"),
            (14, self.refused, self.NO_CONNECTION),
        )
        self.check((0, self.ready, self.READY), (9, self.empty, "keep"), (10, self.empty, self.NO_TIMELINE))

    def test_short_gap_changes_nothing(self):
        self.check((0, self.ready, self.READY), (2, self.refused, "keep"), (9, self.ready, self.READY), (18, self.refused, "keep"))

    def test_closed_appears_at_once_and_the_next_start_is_not_a_gap(self):
        self.check(
            (0, self.ready, self.READY),
            (2, self.empty, "keep"),
            (3, self.closed, self.CLOSED),
            (5, {"process": 8, "age": 1, **self.refused}, self.STARTING),
        )

    def test_deleted_timeline_has_its_screen_at_once_and_until_the_undo(self):
        self.check(
            (0, self.ready, self.READY),
            (2, self.deleted, self.DELETED),
            (4, self.refused, "keep"),
            (6, self.deleted, self.DELETED),
            (8, self.ready, self.READY),
            (10, self.only_one_deleted, self.DELETED),
            (12, self.ready, self.READY),
            (14, self.closed, self.CLOSED),
        )

    def test_open_timeline_is_asked_for_at_once_after_the_only_one_was_deleted(self):
        empty = {**self.empty, "project": "p1"}
        self.check((0, self.ready, self.READY), (2, self.only_one_deleted, self.DELETED), (3, self.click, None), (4, empty, self.NO_TIMELINE))

    def test_missing_function_has_its_screen_after_two_answers_until_it_is_there(self):
        """One answer may come from a Resolve that is just starting or quitting."""
        shown = self.INCOMPATIBLE % "21.3"
        new = {"version": "21.3"}
        lacking = {**new, "answer": "function missing"}
        self.check(
            (0, {**new, **self.ready}, self.READY),
            (2, lacking, "keep"),
            (2.1, lacking, "keep"),
            (4, {**new, **self.ready}, self.READY),
            (6, lacking, "keep"),
            (8, lacking, shown),
            (10, lacking, shown),
            (12, {**new, **self.closed}, self.CLOSED),
            (14, {**lacking, "process": 8}, "keep"),
            (16, {**lacking, "process": 8}, shown),
            (18, {**new, **self.ready, "process": 8}, self.READY),
        )
        self.check((0, {"answer": "function missing"}, "keep"), (2, {"answer": "function missing"}, self.INCOMPATIBLE % "21.2.2"))

    def test_newer_version_that_has_every_function_has_no_notice(self):
        self.check(*[(0, {"version": v, **self.ready}, self.READY) for v in ("21.2.2", "21.3", "30.0")])

    def test_restart_between_two_checks_is_not_a_gap(self):
        self.check((0, self.ready, self.READY), (2, {"process": 8, "age": 1, **self.refused}, self.STARTING))


# It adds to EDITED_TIMELINE. Resolve duplicates a timeline until the test ends Python or the file "end" says how it
# ends: "none" if Resolve refuses, or "quit" if it quits meanwhile. The file "duplicating" has the name that the new one will get. names.json
# has the names of the timelines with another name than "Cut".
DUPLICATED_TIMELINE = EDITED_TIMELINE + """
resolve_ops.fingerprints = lambda project, timeline: dict.fromkeys(items())

def names():
    path = FOLDER / "names.json"
    return json.loads(path.read_text()) if path.exists() else {}

def duplicate_timeline(timeline, name):
    (FOLDER / "duplicating.new").write_text(name)
    (FOLDER / "duplicating.new").replace(FOLDER / "duplicating")
    while not (FOLDER / "end").exists():
        time.sleep(0.01)
    return None if (FOLDER / "end").read_text() == "none" else None()

def delete_timelines(pool, deleted):
    left = [i for i in timelines()["found"] if i not in [t.id for t in deleted]]
    (FOLDER / "timelines.json").write_text(json.dumps({"found": left, "listed": left}))
    return True

Timeline.GetName = lambda self: names().get(self.id, "Cut")
Timeline.DuplicateTimeline = duplicate_timeline
MediaPool.DeleteTimelines = delete_timelines
Project.SetCurrentTimeline = lambda self, timeline: True if not (FOLDER / "end").exists() or (FOLDER / "end").read_text() == "none" else None()
"""


class CutDuplicationTest(EditedTimelineTest):
    """A creation that ends while Resolve still duplicates the timeline, so nobody has heard the ID of the new one."""

    LEFT = {"id": "clean-2", "name": "Cut v1 (unfinished)"}

    def setUp(self):
        super().setUp()
        (self.code / "DaVinciResolveScript.py").write_text(DUPLICATED_TIMELINE)
        self.process = self.ready_app()
        self.decide("b", "no")

    def start_duplication(self):
        shown = self.get("/api/session")
        body = json.dumps({key: shown[key] for key in ("timeline", "clips", "others")})
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/api/create", body, {"Host": "localhost:%d" % self.port, "Cookie": self.cookie, "X-Select-Tool": "1"})
        self.wait_until((self.folder / "duplicating").exists, "Resolve was not asked for a duplicate")
        self.assertEqual((self.folder / "duplicating").read_text(), self.LEFT["name"])
        return connection

    def stop_python_during_duplication(self):
        self.start_duplication()
        self.process.kill()
        self.process.wait()

    def finish_duplication(self):
        """Resolve makes the new timeline, although Python is gone, and opens it."""
        self.write_at_once("names.json", {"clean-2": self.LEFT["name"]})
        self.have_timelines("clean-2", "timeline-1")

    def unfinished(self):
        answer = self.get("/api/unfinished?project=project-1")
        return answer["unfinished"], answer["look_again"]

    def answer(self, answer):
        return self.ask("/api/unfinished", {"timeline": "clean-2", "answer": answer}, Cookie=self.cookie, X_Select_Tool="1")

    def test_app_asks_about_a_timeline_that_was_made_before_python_started_again(self):
        for answer, left in (("delete", ["timeline-1"]), ("keep", ["clean-2", "timeline-1"])):
            with self.subTest(answer):
                self.have_timelines("timeline-1")
                (self.folder / "duplicating").unlink(missing_ok=True)
                self.process = self.ready_app()
                self.stop_python_during_duplication()
                self.finish_duplication()
                self.ready_app()
                shown = self.get("/api/session?timeline=timeline-1")
                self.assertEqual((shown["unfinished"], shown["look_again"]), ([self.LEFT], False))
                self.assertEqual(self.answer(answer)[0], 200)
                self.assertEqual(self.unfinished(), ([], False))
                self.assertEqual(json.loads((self.folder / "timelines.json").read_text())["found"], left)

    def test_timeline_that_resolve_makes_later_is_found_by_the_next_look(self):
        self.stop_python_during_duplication()
        self.ready_app()
        shown = self.get("/api/session")
        self.assertEqual((shown["unfinished"], shown["look_again"]), ([], True))
        self.assertEqual(self.unfinished(), ([], True))
        self.finish_duplication()
        self.assertEqual(self.unfinished(), ([self.LEFT], False))
        self.assertEqual(self.unfinished(), ([self.LEFT], False))  # Until the user answers.

    def test_name_is_forgotten_if_there_is_no_such_timeline_after_ten_minutes(self):
        self.stop_python_during_duplication()
        path = self.data / "unfinished timelines.json"
        [(key, entry)] = json.loads(path.read_text()).items()
        self.assertAlmostEqual(entry["since"], time.time(), delta=60)
        self.ready_app()
        for minutes, look_again in ((9, True), (11, False)):
            path.write_text(json.dumps({key: {**entry, "since": time.time() - 60 * minutes}}))
            self.assertEqual(self.unfinished(), ([], look_again))
        self.finish_duplication()  # A timeline that gets this name now is another one.
        self.assertEqual(self.unfinished(), ([], False))

    def test_timeline_without_an_id_is_looked_for_again(self):
        """After a switch of the project, the old objects answer None to everything."""
        self.stop_python_during_duplication()
        with (self.code / "resolve_ops.py").open("a") as code:
            code.write("\nreal_find = find_by_name\ndef find_by_name(project, name):\n    found = real_find(project, name)\n"
                       "    if found and (sys.modules['DaVinciResolveScript'].FOLDER / 'switch').exists():\n        found.id = None\n    return found\n")
        self.finish_duplication()
        (self.folder / "switch").touch()
        self.ready_app()
        self.assertEqual(self.unfinished(), ([], True))
        (self.folder / "switch").unlink()
        self.assertEqual(self.unfinished(), ([self.LEFT], False))

    def test_timeline_with_the_same_name_in_another_project_is_not_asked_about(self):
        self.stop_python_during_duplication()
        self.finish_duplication()
        self.open_projects("project-2")
        self.ready_app()
        shown = self.get("/api/session")
        self.assertEqual((shown["unfinished"], shown["look_again"]), ([], False))
        self.assertEqual(self.ask("/api/unfinished?project=project-1", Cookie=self.cookie)[0], 404)
        self.assertEqual(self.answer("delete")[0], 409)

    def test_timeline_is_asked_about_if_resolve_quit_while_it_made_it(self):
        connection = self.start_duplication()
        (self.folder / "end").write_text("quit")
        response = connection.getresponse()
        self.assertEqual(response.status, 409)
        self.assertIn(b"Resolve closed before the clean timeline was finished", response.read())
        self.finish_duplication()
        self.assertEqual(self.unfinished(), ([self.LEFT], False))

    def test_nothing_is_left_to_ask_about_if_resolve_refuses_to_duplicate(self):
        connection = self.start_duplication()
        (self.folder / "end").write_text("none")
        response = connection.getresponse()
        self.assertEqual(response.status, 409)
        self.assertIn(b"could not duplicate", response.read())
        self.assertEqual(self.unfinished(), ([], False))


class RequiredFunctionsTest(unittest.TestCase):
    def test_list_has_every_resolve_function_in_the_code_and_no_other(self):
        """This compares names only. It cannot see that a listed name is also needed on another kind of object."""
        used = set()
        for name in ("resolve_ops.py", "select_tool.py"):
            tree = ast.parse((ROOT / name).read_text())
            imported = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and re.match(r"[A-Z][a-z]", node.attr):
                    if not (isinstance(node.value, ast.Name) and node.value.id in imported):
                        used.add(node.attr)
        self.assertEqual({name for names in resolve_ops.REQUIRED_FUNCTIONS.values() for name in names}, used)


class NothingToCreateTest(unittest.TestCase):
    def test_reason_uses_the_words_of_the_page(self):
        reasons = {
            "": "No clip on this timeline is rejected, so there is nothing to leave out.",
            "ab": "Every clip is rejected, so the new timeline would be empty.",
        }
        for rejected, reason in reasons.items():
            with self.subTest(rejected), mock.patch("resolve_ops.fingerprints", return_value={"a": 1, "b": 2}):
                with self.assertRaises(resolve_ops.ResolveError) as raised:
                    resolve_ops.create_clean_timeline(mock.Mock(), mock.Mock(), set(rejected), mock.Mock(), mock.Mock())
                self.assertEqual(str(raised.exception), reason)


class TerminalTest(ServerTest):
    def start_script(self):
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        self.process = process = self.run_python(self.code / "select_tool.py", "--no-open", "--port", self.port, env=self.environment)
        self.assertIn("Rejectotron 3000 is running at http://localhost:%d" % self.port, process.stdout.readline())

    def test_terminal_script_has_no_secret_and_uses_its_own_data_folder(self):
        self.start_script()
        self.assertEqual(self.ask("/")[0], 200)
        body = {"timeline": TIMELINE, "clip": "c1", "value": "yes"}
        self.assertEqual(self.ask("/api/decision", body)[0], 403)
        self.assertEqual(self.ask("/", Host="example.com")[0], 403)
        self.assertEqual(self.ask("/api/decision", body, X_Select_Tool="1")[0], 200)
        self.assertTrue((self.code / "data" / (TIMELINE + ".json")).exists())

    def test_terminal_script_makes_previews_with_ffmpeg(self):
        film = self.folder / "film.mov"
        film.touch()
        self.put_in_resolve([{"id": "a", "path": str(film)}])
        # Its exit code 3 has no special meaning, unlike the one of the app's own program.
        self.write_program(self.folder / "ffmpeg", "#!/bin/bash\necho no luck >&2; exit 3")
        self.environment["PATH"] = "%s:%s" % (self.folder, self.environment["PATH"])
        self.start_script()
        self.ask("/api/session")
        state = lambda: json.loads(self.ask("/api/previews?want=a:10-34")[1])
        self.wait_until(lambda: state()["state"] != "working", "The preview did not end")
        self.assertEqual(state(), {"state": "failed", "reason": "other", "error": "no luck"})
        self.process.kill()  # Ends its output, so the next line cannot wait for ever.
        self.assertEqual(self.process.stdout.read(), "A clip has no preview: no luck\n")


if __name__ == "__main__":
    unittest.main()
