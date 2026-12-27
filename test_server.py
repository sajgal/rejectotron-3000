#!/usr/bin/env python3
"""Start the server the way the Mac app does, and as the terminal script, and send it requests. Resolve is not needed.

Run: python3 test_server.py
"""
import http.client
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from test_resolve import write_film

ROOT = Path(__file__).resolve().parent
SECRET = "5e" * 32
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

def other_items_count(timeline):
    return 0

def create_clean_timeline(project, original, rejected, remember, forget):
    import pathlib, time
    remember("clean-1")
    (pathlib.Path(__file__).parent.parent / "started").touch()
    time.sleep(1)
    forget("clean-1")
    return "clean-1", "Cut v1", {"c1": "n1"}
"""

# A stand-in for Resolve. Its open timeline has the clips in clips.json.
CLIPS_IN_RESOLVE = """
class Timeline:
    GetUniqueId = lambda self: "timeline-1"
    GetName = lambda self: "Cut"

class Project:
    GetUniqueId = lambda self: "project-1"
    GetName = lambda self: "Project"
    GetCurrentTimeline = lambda self: Timeline()

def get_project():
    return Project()

def all_timelines(project):
    return [Timeline()]

def judged_items(timeline):
    import json, pathlib
    return json.loads((pathlib.Path(__file__).parent.parent / "clips.json").read_text())

def clip_info(timeline, item):
    return {"name": item["id"], "start": 0, "seconds": 1, "speed": 100, "source": [10, 34], "fps": 24.0, **item}

def other_items_count(timeline):
    return 0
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
esac
"""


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

    def put_in_resolve(self, clips):
        with (self.code / "resolve_ops.py").open("a") as code:
            code.write(CLIPS_IN_RESOLVE)
        (self.folder / "clips.json").write_text(json.dumps(clips))

    def wait_until(self, happened, message):
        deadline = time.monotonic() + 20
        while not happened():
            self.assertLess(time.monotonic(), deadline, message)
            time.sleep(0.02)

    def run_python(self, *arguments, **options):
        process = subprocess.Popen(
            [sys.executable, "-B", *map(str, arguments)],
            **options,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        def stop():
            process.kill()
            process.wait()
            for pipe in (process.stdin, process.stdout, process.stderr):
                pipe.close()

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
        self.wait_until((self.folder / "started").exists, "The creation did not start")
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
        status, answer = self.ask("/api/previews?want=" + ",".join(clips), Cookie=self.cookie)
        self.assertEqual(status, 200, answer)
        return json.loads(answer)

    def finished(self, *clips):
        """The state of the first clip once its preview is ready or has failed."""
        self.wait_until(lambda: self.want(*clips)["state"] != "working", "The preview did not end")
        return self.want(*clips)

    def preview(self, clip):
        return self.ask("/preview.mp4?clip=" + clip, Cookie=self.cookie)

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
        self.assertEqual(self.runs(), ["start a", "start b"])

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

    def test_raw_film_without_the_player_gives_code_5(self):
        film = self.folder / "film.braw"
        film.write_text("no film")
        # Without this service, macOS finds no app at all.
        without_player = 'mach-lookup (global-name "com.apple.lsd.mapdb")'
        self.assertEqual(self.run_program(film, deny=without_player)[0], 5)


class TerminalTest(ServerTest):
    def start_script(self):
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        process = self.run_python(self.code / "select_tool.py", "--no-open", "--port", self.port, env=self.environment)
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
        state = lambda: json.loads(self.ask("/api/previews?want=a")[1])
        self.wait_until(lambda: state()["state"] != "working", "The preview did not end")
        self.assertEqual(state(), {"state": "failed", "reason": "other", "error": "no luck"})


if __name__ == "__main__":
    unittest.main()
