#!/usr/bin/env python3
"""Go through the clips of a Resolve timeline and create a clean timeline without the ones you reject.

Run: python3 select_tool.py
"""
import argparse
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import resolve_ops as ops

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
PREVIEWS = DATA / "previews"
CACHE_LIMIT = 5 * 1024 ** 3
PREVIEW_PROGRAM = None  # The app sets the path of its own program. The terminal script has none and uses ffmpeg.

clips = {}  # clip key -> clip_info, filled when a timeline is loaded or edited
strips = {}  # clip key -> (jpeg bytes, layout), kept for this run only. The layout also says whether the file was missing.

# Held while something is written that must not stop halfway. The Mac app's start code takes it before it exits.
# A function that needs ops.LOCK too takes this one first.
MUST_FINISH = threading.Lock()


def clip_key(clip):
    """The clip ID and the source range, such as "<id>:0-48". A trimmed clip keeps its ID but needs another preview and other
    still frames. index.html makes the same key."""
    return "%s:%s-%s" % (clip["id"], *clip["source"])


# --- Decisions on disk ----------------------------------------------------


def state_path(timeline_id):
    if not re.fullmatch(r"[\w-]+", timeline_id or ""):
        raise ops.ResolveError("Unknown timeline.")
    return DATA / (timeline_id + ".json")


def load_state(timeline_id):
    path = state_path(timeline_id)
    return json.loads(path.read_text()) if path.exists() else {"decisions": {}}


def save_state(timeline_id, state):
    write_json(state_path(timeline_id), state)


def write_json(path, content):
    """Replace the file at once, so a stop never leaves half of it."""
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(content, indent=1))
    temp.replace(path)


# --- Settings -------------------------------------------------------------


def settings_path():
    return DATA / "app settings.json"  # The space keeps it apart from the file of any timeline ID.


def load_settings():
    """What the user chose in the page and finds again after a quit."""
    path = settings_path()
    return json.loads(path.read_text()) if path.exists() else {"lut": False}


def save_settings(body):
    if not isinstance(body["lut"], bool):
        raise ValueError("bad setting")
    with MUST_FINISH:
        write_json(settings_path(), {"lut": body["lut"]})
    return {}


# --- Unfinished timelines -------------------------------------------------


def unfinished_path():
    return DATA / "unfinished timelines.json"  # The spaces keep it apart from the file of any timeline ID.


def load_unfinished():
    """Timeline ID -> the IDs of its project and its original.

    While Resolve duplicates the original, nobody knows the new ID. Until then, name_key() stands in its place, and the entry also has the name.
    A timeline that is missing from its project stays here, because an undo in Resolve can bring it back.
    """
    path = unfinished_path()
    return json.loads(path.read_text()) if path.exists() else {}


def save_unfinished(unfinished):
    write_json(unfinished_path(), unfinished)


LONGEST_DUPLICATION = 600  # Seconds. Resolve needs a few for 500 clips.


def name_key(project_id, name):
    return "%s %s" % (project_id, name)  # The space keeps it apart from any timeline ID.


def remember_name(project_id, original_id, name):
    entry = {"project": project_id, "original": original_id, "name": name, "since": time.time()}
    save_unfinished({**load_unfinished(), name_key(project_id, name): entry})


def remember_id(project_id, original_id, name, timeline_id):
    """Put the ID in the place of the name, in one step, so a stop never loses both."""
    others = without(load_unfinished(), name_key(project_id, name))
    save_unfinished({**others, timeline_id: {"project": project_id, "original": original_id}})


def forget_unfinished(*keys):
    save_unfinished(without(load_unfinished(), *keys))


def without(unfinished, *keys):
    return {key: value for key, value in unfinished.items() if key not in keys}


def replace_names_with_ids(project):
    """Save the ID of each unfinished timeline that Resolve made after Python had stopped. The answer is whether one is still missing.

    After LONGEST_DUPLICATION a missing one never comes, so its name is forgotten. Later, another timeline may get that name.
    """
    project_id = project.GetUniqueId()
    is_missing_one = False
    for entry in load_unfinished().values():
        if entry["project"] != project_id or "name" not in entry:
            continue
        timeline = ops.find_by_name(project, entry["name"])
        timeline_id = timeline and timeline.GetUniqueId()
        if timeline_id:
            remember_id(project_id, entry["original"], entry["name"], timeline_id)
        # After a switch to another project, the old objects answer None to everything.
        elif time.time() - entry["since"] > LONGEST_DUPLICATION and project.GetUniqueId() == project_id:
            forget_unfinished(name_key(project_id, entry["name"]))
        else:
            is_missing_one = True
    return is_missing_one


class StillCreating(ops.ResolveError):
    pass


@contextlib.contextmanager
def only_creation():
    """Fail if another process with the same data folder is creating a clean timeline.

    After a crash of the app, the old Python finishes its timeline while a new one may already run.
    macOS releases the lock however the process ends.
    """
    with (DATA / "creation.lock").open("w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise StillCreating("Another clean timeline is still being created. Try again when it is finished.")
        yield


def unfinished_timelines(project):
    """The unfinished timelines with a saved ID in this project.

    One with another name is left out: the user renamed it, or Python stopped just after it was finished.
    """
    project_id = project.GetUniqueId()
    saved = [key for key, value in load_unfinished().items() if value["project"] == project_id and "name" not in value]
    found = [project.GetTimelineFromUniqueId(timeline_id) for timeline_id in saved]
    return [t for t in found if t and ops.has_unfinished_name(t)]


# --- Previews -------------------------------------------------------------


# What the exit codes of the app's preview program mean. Every other code is "other".
FAILURE_REASONS = {3: "access refused", 4: "raw extension off", 5: "raw player missing"}


def preview_command(clip, target):
    first, last = clip["source"]
    frames = max(1, last - first)
    if PREVIEW_PROGRAM:
        return [str(PREVIEW_PROGRAM), clip["path"], str(first), str(frames), repr(clip["fps"]), str(target)]
    # The M2 decodes HEVC in hardware but not the Panasonic 10-bit 4:2:2 H.264.
    hardware = ["-hwaccel", "videotoolbox"] if clip["path"].lower().endswith(".mp4") else []
    return (
        [shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg", "-nostdin", "-y", "-v", "error"]
        + hardware
        + ["-ss", "%.4f" % (first / clip["fps"]), "-t", "%.4f" % (frames / clip["fps"])]
        + ["-i", clip["path"], "-map", "0:v:0", "-map", "0:a:0?"]
        + ["-vf", "scale=960:960:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=fast_bilinear,format=yuv420p"]
        + ["-c:v", "h264_videotoolbox", "-b:v", "3M", "-c:a", "aac", "-ac", "2"]
        + ["-movflags", "+faststart", "-f", "mp4", str(target)]
    )


class Previews:
    """Encodes small H.264 files one at a time, in the order the page asks for."""

    def __init__(self):
        self.wanted = []
        self.running = None  # (clip key, process)
        self.failed = {}  # clip key -> {"reason", "error"}. The reason is "offline", "other" or one of FAILURE_REASONS.
        self.tried = set()  # The keys of clips that failed once for no known reason. They get one more try.
        self.killed = False  # Whether the running process was killed here. Any other end by a signal is a crash.
        self.outdated = False  # Whether the user came back to the window after the running process started.
        self.deleting = False
        self.wake = threading.Condition()
        self._remove_half_made()
        threading.Thread(target=self._work, daemon=True).start()

    @staticmethod
    def path(clip):
        content = json.dumps([clip["path"], clip["source"], clip["fps"]])
        return PREVIEWS / (hashlib.sha1(content.encode()).hexdigest() + ".mp4")

    def state(self, key):
        clip = clips.get(key)
        if not clip:
            return {"state": "failed", "reason": "other", "error": "This clip is no longer on the timeline."}
        if self.path(clip).exists():
            return {"state": "ready"}
        failure = self.failed.get(key)
        return {"state": "failed", **failure} if failure else {"state": "working"}

    def want(self, keys):
        """Make these previews in this order and no others. A clip whose missing file is back gets a new try."""
        offline = [c for c in keys if self.failed.get(c, {}).get("reason") == "offline"]
        back = [c for c in offline if not is_missing(c)]
        with self.wake:
            for key in back:
                self.failed.pop(key, None)
            self.wanted = [c for c in keys if c in clips]
            if self.running and self.running[0] not in self.wanted:
                self._kill()
            self.wake.notify_all()

    def check_again(self):
        """Forget the failures that the user can fix in macOS. The page asks again for the previews it needs."""
        with self.wake:
            self.failed = {c: f for c, f in self.failed.items() if f["reason"] not in FAILURE_REASONS.values()}
            self.outdated = True
            self.wake.notify_all()

    def stop(self):
        """Stop the running preview for good. The lock stays taken, so no other one can start."""
        self.wake.acquire()
        self._kill()

    def delete_all(self):
        """Delete every preview, also the one that is being made. The page asks again for the ones it needs."""
        with self.wake:
            self.deleting = True  # Nothing new starts while this waits for the running one to end.
            try:
                self._kill()
                self.wake.wait_for(lambda: not self.running)
                self._remove_half_made()
                for preview in PREVIEWS.glob("*.mp4"):
                    preview.unlink(missing_ok=True)
                self.wanted = []
                self.failed = {}
                self.tried = set()
            finally:
                self.deleting = False
                self.wake.notify_all()

    def _kill(self):
        if self.running:
            self.killed = True
            self.running[1].kill()

    def _fail(self, key, error, reason="other"):
        """Remember why this clip cannot play. Without a known reason, it first gets one more try."""
        if reason == "other" and is_missing(key):
            reason = "offline"  # Its drive was disconnected while the preview was being made.
        if reason == "other" and clips[key]["path"] and key not in self.tried:
            self.tried.add(key)
            return
        self.tried.discard(key)
        if reason in FAILURE_REASONS.values() and self.outdated:
            return  # The user may have fixed it since, so it is tried again.
        if not PREVIEW_PROGRAM:
            print("A clip has no preview: %s" % error, flush=True)  # The page does not show it. ffmpeg may be missing.
        self.failed[key] = {"reason": reason, "error": str(error)}

    def _next(self):
        if self.deleting:
            return None
        for key in self.wanted:
            if key not in self.failed and key in clips and not self.path(clips[key]).exists():
                return key
        return None

    def _work(self):
        while True:
            with self.wake:
                self.wake.wait_for(self._next)
                key = self._next()
                clip = clips[key]
                if not clip["path"]:
                    self._fail(key, "This clip has no file of its own.")
                    continue
                if is_missing(key):
                    self._fail(key, "The original file is offline.", "offline")
                    continue
                target = self.path(clip)
                temp = target.with_suffix(".part")
                try:
                    PREVIEWS.mkdir(parents=True, exist_ok=True)  # Anyone may empty a folder of caches at any time.
                    process = subprocess.Popen(preview_command(clip, temp), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                except OSError as error:
                    self._fail(key, error)
                    continue
                self.running = (key, process)
                self.killed = False
                self.outdated = False
            errors = process.communicate()[1].decode(errors="replace").strip()
            with self.wake:
                self.running = None
                if process.returncode == 0:
                    try:
                        temp.replace(target)
                        self.tried.discard(key)
                    except OSError as error:
                        self._fail(key, error)
                elif not self.killed:
                    reason = FAILURE_REASONS.get(process.returncode, "other") if PREVIEW_PROGRAM else "other"
                    self._fail(key, errors.splitlines()[-1] if errors else "The preview failed.", reason)
                with contextlib.suppress(OSError):
                    self._remove_half_made()
                    self._trim_cache()
                self.wake.notify_all()

    @staticmethod
    def _remove_half_made():
        """Only one preview is made at a time, so none of these is in use. macOS leaves the .sb- files behind."""
        for pattern in ("*.part", "*.sb-*"):
            for leftover in PREVIEWS.glob(pattern):
                leftover.unlink(missing_ok=True)

    @staticmethod
    def _trim_cache():
        """Delete the oldest previews until the rest fits."""
        files = sorted(((f.stat(), f) for f in PREVIEWS.glob("*.mp4")), key=lambda x: x[0].st_mtime, reverse=True)
        total = 0
        for stat, f in files:
            total += stat.st_size
            if total > CACHE_LIMIT:
                f.unlink(missing_ok=True)


# --- Requests from the page -----------------------------------------------


def in_turns(items, action):
    """The result of the action for each item. In between, other requests get a chance to use Resolve.

    That works only if the caller does not hold ops.LOCK. A caller that needs the timeline to stay the same holds it.
    """
    results = []
    for n in range(0, len(items), 20):
        if n:
            time.sleep(0.001)  # Without it, this thread would take the lock again before one that waits for it.
        with ops.LOCK:
            results += [action(item) for item in items[n : n + 20]]
    return results


def read_clips(timeline):
    """The clips and the number of other items. The page shows them and sends them back when the user confirms.

    Previews look the clips up in the global clips, so this updates it too.
    """
    with ops.LOCK:
        judged, base = ops.judged_items(timeline), ops.timeline_base(timeline)
        everything = list(ops.every_item(timeline))
    found = in_turns(judged, lambda item: ops.clip_info(item, base))
    clips.update({clip_key(c): c for c in found})
    return {
        "clips": [{k: c[k] for k in ("id", "name", "start", "seconds", "speed", "source")} for c in found],
        "others": ops.other_items_count(everything, judged, in_turns),
    }


def list_id(found):
    """A short text that is the same for two lists if no clip was added, removed, moved, trimmed or given another speed."""
    places = [[c[k] for k in ("id", "start", "seconds", "speed", "source")] for c in found]
    return hashlib.sha1(json.dumps(places).encode()).hexdigest()


def read_for_page(timeline, timeline_id):
    shown = read_clips(timeline)
    decisions = load_state(timeline_id)["decisions"]
    return {
        **shown,
        "list_id": list_id(shown["clips"]),
        "decisions": {c["id"]: decisions[c["id"]] for c in shown["clips"] if c["id"] in decisions},
    }


def edited_clips(timeline_id):
    """What the page needs after an edit in Resolve. The user goes on meanwhile, so this does not hold ops.LOCK for long."""
    with ops.LOCK:
        timeline = ops.get_timeline(ops.get_project(), timeline_id)
    return read_for_page(timeline, timeline_id)


def unfinished_to_ask_about(project):
    """The unfinished timelines, and whether the page should look again because another one may still appear."""
    if not load_unfinished():
        return {"unfinished": [], "look_again": False}
    try:
        with only_creation():
            look_again = replace_names_with_ids(project)
            found = [{"id": t.GetUniqueId(), "name": t.GetName()} for t in unfinished_timelines(project)]
            return {"unfinished": found, "look_again": look_again}
    except StillCreating:
        return {"unfinished": [], "look_again": True}


def unfinished_in(project_id):
    with ops.LOCK:
        return unfinished_to_ask_about(get_open_project(project_id))


def get_open_project(project_id):
    project = ops.get_project()
    if project_id and project.GetUniqueId() != project_id:
        raise ops.NoSuchTimeline("Another project was opened in Resolve.")
    return project


def resolve_state(timelines, process=None):
    """The state of Resolve and of one timeline, for the check that the app makes every 2 seconds.

    "Timelines" is project ID -> the ID of the timeline that the app remembers in that project. The answer is about the one of
    the open project. It says that this timeline was deleted, or which list of clips it has. It says neither if the app remembers
    none there or if Resolve is changing it at this moment.
    "Process" is the ID of the running Resolve. For each one, this checks once that it has every function that the code uses.
    """
    with ops.LOCK:
        ops.function_check.use(process)
        state = ops.connection_state()
    timeline_id = timelines.get(state.get("project"))
    if not timeline_id:
        return state
    try:
        with ops.LOCK:
            project = ops.get_project()
            if project.GetUniqueId() != state["project"]:
                return state  # Another project was opened just now. The next check reads that one.
            try:
                timeline = ops.get_timeline(project, timeline_id)
            except ops.NoSuchTimeline:
                deleted = ops.is_deleted(state["project"], timeline_id)
                return {**state, "timeline": timeline_id, "deleted": True} if deleted else state
            if state["state"] != "ready":
                return state
            ops.function_check.require_on_timeline(timeline)
            judged, base = ops.judged_items(timeline), ops.timeline_base(timeline)
        found = in_turns(judged, lambda item: ops.clip_place(item, base))
    except ops.NotConnected:
        return {"state": "not connected"}
    except ops.FunctionMissing:
        return {"state": "function missing"}
    except ops.ResolveError:
        return state
    except TypeError as error:
        if ops.is_from_stopped_resolve(error):
            return {"state": "not connected"}
        raise
    return {**state, "timeline": timeline_id, "list_id": list_id(found)}


def session(timeline_id, project_id=None):
    """Everything that the page shows about this timeline, or about the open one. With a project ID, only from that project."""
    with ops.LOCK:
        project = get_open_project(project_id)
        timeline = ops.get_timeline(project, timeline_id) if timeline_id else project.GetCurrentTimeline()
        if not timeline:
            raise ops.ResolveError("Open a timeline in Resolve first.")
        timeline_id = timeline.GetUniqueId()
        newer = ops.newer_timeline(project, timeline)
        return {
            "project": project.GetName(),
            "project_id": project.GetUniqueId(),
            "timeline": timeline_id,
            "timelines": [{"id": t.GetUniqueId(), "name": t.GetName()} for t in ops.all_timelines(project)],
            **read_for_page(timeline, timeline_id),
            "next": ops.next_version_name(project, timeline.GetName()),
            "newer": newer and {"id": newer.GetUniqueId(), "name": newer.GetName()},
            **unfinished_to_ask_about(project),
            "settings": load_settings(),
        }


def decide(body):
    if body["value"] not in ("yes", "no", None):
        raise ValueError("bad decision")
    with MUST_FINISH:
        state = load_state(body["timeline"])
        if body["value"]:
            state["decisions"][body["clip"]] = body["value"]
        else:
            state["decisions"].pop(body["clip"], None)
        save_state(body["timeline"], state)
    return {}


def create(body):
    try:
        return create_if_unchanged(body)
    except TypeError as error:
        if ops.is_from_stopped_resolve(error):
            raise ops.ClosedDuringCreation() from error
        raise


def create_if_unchanged(body):
    with MUST_FINISH, ops.LOCK, only_creation():
        project = ops.get_project()
        original = ops.get_timeline(project, body["timeline"])
        if read_clips(original) != {"clips": body["clips"], "others": body["others"]}:
            return {"changed": True}
        project_id = project.GetUniqueId()

        def remember(name, new_id=None):
            if new_id:
                remember_id(project_id, body["timeline"], name, new_id)
            else:
                remember_name(project_id, body["timeline"], name)

        decisions = load_state(body["timeline"])["decisions"]
        rejected = {clip for clip, value in decisions.items() if value == "no"}
        clean_id, name, new_ids = ops.create_clean_timeline(
            project,
            original,
            rejected,
            remember=remember,
            forget=lambda name, new_id: forget_unfinished(name_key(project_id, name), new_id),
        )
        # Picked clips carry over, so only the skipped clips are still undecided.
        carried = {new: "yes" for old, new in new_ids.items() if decisions.get(old) == "yes"}
        save_state(clean_id, {"decisions": carried})
        return {"timeline": clean_id, "name": name, "kept": len(new_ids)}


def answer_unfinished(body):
    """The answer to whether an unfinished timeline should be deleted. After "keep", nobody asks about it again."""
    if body["answer"] not in ("delete", "keep"):
        raise ValueError("bad answer")
    with MUST_FINISH, ops.LOCK, only_creation():
        if body["answer"] == "delete":
            project = ops.get_project()
            found = [t for t in unfinished_timelines(project) if t.GetUniqueId() == body["timeline"]]
            if not found:
                raise ops.ResolveError("That unfinished timeline is not in the project that is open in Resolve, so nothing was deleted.")
            ops.delete_unfinished(project, found[0], load_unfinished()[body["timeline"]]["original"])
        forget_unfinished(body["timeline"])
    return {}


def is_missing(key):
    """Whether the original file of this clip is missing. A clip without a file of its own misses none."""
    path = clips.get(key, {}).get("path")
    return bool(path) and not os.path.isfile(path)


def strip(timeline_id, key):
    """The layout of the still frames. Its key differs from the one asked for if the clip was trimmed since.

    While the file is missing, they may only say "Media Offline". They are made again once it is back.
    """
    missing = is_missing(key)
    old = strips.get(key)
    if old and (missing or not old[1]["offline"]):
        return old[1]
    clip_id = key.partition(":")[0]
    with ops.LOCK:
        timeline = ops.get_timeline(ops.get_project(), timeline_id)
        item = timeline.GetItemsByUniqueIds([clip_id])[0]
        if not item:
            raise ops.ResolveError("This clip is no longer on the timeline.")
        source = ops.source_range(item)
        picture, layout = ops.frame_strip(item)
        if ops.source_range(item) != source:
            raise ops.HalfEdited()  # Nobody can tell which range the pictures show.
    current_key = clip_key({"id": clip_id, "source": source})
    layout = {**layout, "key": current_key, "offline": missing, "made": time.time_ns()}
    strips[current_key] = picture, layout
    return layout


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, body, kind="application/json", status=200, headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600" if kind == "image/jpeg" else "no-store")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def forbid(self):
        # If the body was not read yet, it would be taken for the next request, so the connection ends here.
        self.reply({"error": "Forbidden"}, status=403, headers=[("Connection", "close")])

    def has_secret(self):
        """Whether the request carries the app's cookie. The terminal script has no secret and accepts every request."""
        if self.server.secret is None:
            return True
        expected = ("secret=" + self.server.secret).encode()
        cookies = (self.headers.get("Cookie") or "").split(";")
        return any(hmac.compare_digest(cookie.strip().encode(), expected) for cookie in cookies)

    def handle_safely(self, action):
        # Other websites open in the browser must not be able to drive Resolve, nor other programs in the app.
        if self.headers.get("Host") not in self.server.allowed_hosts or not self.has_secret():
            return self.forbid()
        try:
            action()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except ops.NoSuchTimeline as error:
            self.reply({"error": str(error)}, status=404)
        except ops.ResolveError as error:
            self.reply({"error": str(error)}, status=409)
        except Exception as error:
            if ops.is_from_stopped_resolve(error):
                return self.reply({"error": str(ops.NotConnected())}, status=409)
            self.reply({"error": "%s: %s" % (type(error).__name__, error)}, status=500)

    def do_GET(self):
        self.handle_safely(self.get)

    def do_POST(self):
        self.handle_safely(self.post)

    def get(self):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/":
            self.reply((ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/api/resolve":
            # Such as "<project ID>:<timeline ID>,<project ID>:<timeline ID>". PythonServer.swift writes it.
            pairs = filter(None, query.get("timelines", "").split(","))
            self.reply(resolve_state(dict(pair.split(":") for pair in pairs), query.get("process")))
        elif url.path == "/api/session":
            self.reply(session(query.get("timeline"), query.get("project")))
        elif url.path == "/api/unfinished":
            self.reply(unfinished_in(query.get("project")))
        elif url.path == "/api/clips":
            self.reply(edited_clips(query.get("timeline")))
        elif url.path == "/api/strip":
            self.reply(strip(query["timeline"], query["clip"]))
        elif url.path == "/api/previews":
            wanted = query.get("want", "").split(",")
            self.server.previews.want(wanted)
            self.reply(self.server.previews.state(wanted[0]))
        elif url.path == "/strip.jpg" and query.get("clip") in strips:
            self.reply(strips[query["clip"]][0], "image/jpeg")
        elif url.path == "/preview.mp4" and query.get("clip") in clips:
            self.send_video(Previews.path(clips[query["clip"]]))
        else:
            self.reply({"error": "Not found"}, status=404)

    def post(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.headers.get("X-Select-Tool") != "1":
            return self.forbid()
        action = {
            "/api/decision": decide,
            "/api/create": create,
            "/api/unfinished": answer_unfinished,
            "/api/settings": save_settings,
            "/api/previews/delete": self.delete_previews,
            "/api/previews/check": self.check_previews,
        }.get(self.path)
        if not action:
            return self.reply({"error": "Not found"}, status=404)
        self.reply(action(json.loads(body)))

    def delete_previews(self, body):
        self.server.previews.delete_all()
        return {}

    def check_previews(self, body):
        self.server.previews.check_again()
        return {}

    def send_video(self, path):
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return self.reply({"error": "Not ready"}, status=404)
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
        if not match:
            return self.reply(data, "video/mp4", headers=[("Accept-Ranges", "bytes")])
        first = int(match.group(1))
        last = min(int(match.group(2) or len(data) - 1), len(data) - 1)
        if first > last:
            return self.reply(b"", "video/mp4", 416, [("Content-Range", "bytes */%d" % len(data))])
        content_range = "bytes %d-%d/%d" % (first, last, len(data))
        self.reply(data[first : last + 1], "video/mp4", 206, [("Accept-Ranges", "bytes"), ("Content-Range", content_range)])


def make_server(port, secret=None):
    """A server that is ready to serve. With a secret, it refuses every request that does not carry it."""
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    ThreadingHTTPServer.daemon_threads = True
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.allowed_hosts = {"127.0.0.1:%d" % server.server_port, "localhost:%d" % server.server_port}
    server.secret = secret
    server.previews = Previews()
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    args = parser.parse_args()

    server = make_server(args.port)
    address = "http://localhost:%d" % args.port
    print("Rejectotron 3000 is running at %s. Press Control-C to stop." % address, flush=True)
    if not args.no_open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.previews.want([])


if __name__ == "__main__":
    main()
