#!/usr/bin/env python3
"""Start the server the way the Mac app does, and as the terminal script, and send it requests. Resolve is not needed.

Run: python3 test_server.py
"""
import http.client
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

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
        self.data = self.folder / "support"
        self.previews = self.folder / "caches" / "previews"
        self.data.mkdir()  # Swift creates both folders before it starts Python.
        self.previews.mkdir(parents=True)

    def run_python(self, *arguments):
        process = subprocess.Popen(
            [sys.executable, "-B", *map(str, arguments)],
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
        process = self.run_python(self.code, "--data", self.data, "--previews", self.previews)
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
        for name in ("half.part", "whole.mp4"):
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
        deadline = time.monotonic() + 10
        while not started.exists():
            self.assertLess(time.monotonic(), deadline, "The creation did not start")
            time.sleep(0.02)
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


class TerminalTest(ServerTest):
    def test_terminal_script_has_no_secret_and_uses_its_own_data_folder(self):
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        process = self.run_python(self.code / "select_tool.py", "--no-open", "--port", self.port)
        self.assertIn("Rejectotron 3000 is running at http://localhost:%d" % self.port, process.stdout.readline())
        self.assertEqual(self.ask("/")[0], 200)
        body = {"timeline": TIMELINE, "clip": "c1", "value": "yes"}
        self.assertEqual(self.ask("/api/decision", body)[0], 403)
        self.assertEqual(self.ask("/", Host="example.com")[0], 403)
        self.assertEqual(self.ask("/api/decision", body, X_Select_Tool="1")[0], 200)
        self.assertTrue((self.code / "data" / (TIMELINE + ".json")).exists())


if __name__ == "__main__":
    unittest.main()
