#!/usr/bin/env python3
"""Try the code against the running DaVinci Resolve Studio, in a test project made for it.

Run: python3 test_resolve.py

Add a check by writing a function with @check. It gets a Bench and fails by raising, usually through expect().
"""
import argparse
import json
import math
import signal
import statistics
import struct
import sys
import tempfile
import threading
import time
import traceback
import wave
from pathlib import Path

import resolve_ops as ops
import select_tool

TEST_PROJECT = "Rejectotron 3000 test"
OTHER_PROJECT = "Rejectotron 3000 other test"
# The ID of the other project while it exists. The script deletes only the project with this ID.
OTHER_PROJECT_ID = Path(__file__).resolve().parent / "build" / "other test project.json"
# Everything the script makes in the test project starts with this. It refuses a project that holds anything else.
PREFIX = "Rejectotron check"
PREFERENCES = Path.home() / "Library/Preferences/Blackmagic Design/DaVinci Resolve/config.user.xml"
FPS = 24
SOUND_RATE = 48000

checks = []


def check(title):
    def add(function):
        checks.append((title, function))
        return function

    return add


def expect(what, actual, expected):
    """Fail if they differ. In dicts, name only the entries that differ."""
    if isinstance(actual, dict) and isinstance(expected, dict) and actual.keys() == expected.keys():
        for key in expected:
            expect("%s > %s" % (what, key), actual[key], expected[key])
    elif actual != expected:
        raise AssertionError("%s\n  expected: %r\n  got:      %r" % (what, expected, actual))


def create_as_page(timeline, page=None):
    """Create a clean timeline the way the page does, from the answer to an earlier session request or a new one."""
    page = page or select_tool.session(timeline.GetUniqueId())
    return select_tool.create({"timeline": page["timeline"], "clips": page["clips"], "others": page["others"]})


def reject_first_clip(timeline):
    clip = ops.judged_items(timeline)[0].GetUniqueId()
    select_tool.decide({"timeline": timeline.GetUniqueId(), "clip": clip, "value": "no"})


class PythonStopped(BaseException):
    """Stands for a stop of Python. The code catches only Exception, so it cleans up as little as after a real stop."""


def cut_off_creation(timeline):
    """Stop a creation before the gaps are closed, and return the unfinished timeline that it leaves."""

    def stop(clean):
        raise PythonStopped()

    before = {t.GetUniqueId() for t in ops.all_timelines(ops.get_project())}
    close_gaps, ops.close_gaps = ops.close_gaps, stop
    try:
        create_as_page(timeline)
    except PythonStopped:
        pass
    finally:
        ops.close_gaps = close_gaps
    [left] = [t for t in ops.all_timelines(ops.get_project()) if t.GetUniqueId() not in before]
    return left


def saved_ids():
    """The saved IDs of unfinished timelines."""
    return list(select_tool.load_unfinished())


# --- Checks ---------------------------------------------------------------


@check("Resolve has every required function")
def functions_exist(bench):
    # The bench has already checked the other kinds, because it uses them to prepare each check.
    item = ops.judged_items(bench.example())[0]
    bench.require("MediaPoolItem", item.GetMediaPoolItem())
    bench.require("Graph", item.GetNodeGraph())
    expect("Kinds of objects that were checked", sorted(bench.checked), sorted(ops.REQUIRED_FUNCTIONS))


@check("The app's own check finds every function, and a deleted timeline lacks none")
def app_finds_every_function(bench):
    timeline = bench.example()
    before, ops.function_check = ops.function_check, ops.FunctionCheck()
    try:
        started = time.monotonic()
        state = ops.connection_state()
        bench.say("The app's first check of the functions took %.0f milliseconds." % ((time.monotonic() - started) * 1000))
        expect("Answer to the app", state, {"state": "ready", "project": bench.project.GetUniqueId()})
        expect("Kinds that have every function", sorted(ops.function_check.complete), sorted(ops.REQUIRED_FUNCTIONS))
    finally:
        ops.function_check = before
    if not bench.project.GetMediaPool().DeleteTimelines([timeline]):
        raise Stop("Resolve could not delete a test timeline.")
    try:
        ops.FunctionCheck().require_on_timeline(timeline)  # The app may still have the old object.
    except ops.FunctionMissing as error:
        raise AssertionError("The app would take a deleted timeline for another version of Resolve. %s" % error)


@check("Reads the clips of a timeline")
def reads_clips(bench):
    timeline = bench.example()
    page = select_tool.session(timeline.GetUniqueId())
    expect("Project", page["project"], TEST_PROJECT)
    expect(
        "Start, seconds and speed of each clip",
        [(c["start"], c["seconds"], c["speed"]) for c in page["clips"]],
        [(0, 2, 100), (48, 1, 100), (72, 2, 100), (144, 1, 100), (192, 1, 200), (216, 1, 100), (240, 2, 100)],
    )
    expect("Items that are not judged", page["others"], 2)
    first = select_tool.clips[select_tool.clip_key(page["clips"][0])]
    expect("File of the first clip", Path(first["path"]).name, bench.film_path.name)
    expect("Source frames of the first clip", first["source"], [0, 48])
    expect("Frame rate of the first clip", first["fps"], FPS)
    expect("Clip IDs are unique", len({c["id"] for c in page["clips"]}), 7)


@check("Renders the still frames of a clip")
def renders_still_frames(bench):
    timeline = bench.example()
    clip = select_tool.clip_key(select_tool.session(timeline.GetUniqueId())["clips"][0])
    layout = select_tool.strip(timeline.GetUniqueId(), clip)
    expect("Clip of the picture", layout["key"], clip)
    picture = select_tool.strips[clip][0]
    expect("Start of the picture, which is a JPEG", picture[:3], b"\xff\xd8\xff")
    if layout["columns"] * layout["rows"] < 6 or layout["width"] < 6:
        raise AssertionError("Expected at least 6 frames, got %r" % layout)


@check("Finds and makes version names")
def version_names(bench):
    base = PREFIX + " Cut"
    made = {t.GetName(): t for t in (bench.timeline(n, []) for n in ("Cut", "Cut v2", "Cut v10", "Cutting v30"))}
    expect("Next name", ops.next_version_name(bench.project, base), base + " v11")
    expect("Next name from a version", ops.next_version_name(bench.project, base + " v2"), base + " v11")
    for name in (base, base + " v2"):
        newer = ops.newer_timeline(bench.project, made[name])
        expect("Newer than '%s'" % name, newer and newer.GetName(), base + " v10")
    expect("Newer than the newest", ops.newer_timeline(bench.project, made[base + " v10"]), None)


@check("Creates a clean timeline and leaves the original as it was")
def creates_clean_timeline(bench):
    original = bench.example()
    before = bench.snapshot(original)
    clips = select_tool.session(original.GetUniqueId())["clips"]
    #         yes, no, skipped, no, yes, skipped, no
    answers = ["yes", "no", None, "no", "yes", None, "no"]
    for clip, answer in zip(clips, answers):
        if answer:
            select_tool.decide({"timeline": original.GetUniqueId(), "clip": clip["id"], "value": answer})

    started = time.monotonic()
    result = create_as_page(original)
    bench.say("Creating the clean timeline took %.1f seconds: 7 clips, 3 rejected." % (time.monotonic() - started))

    expect("Name", result["name"], original.GetName() + " v1")
    expect("Clips kept", result["kept"], 4)
    clean = ops.get_timeline(bench.project, result["timeline"])
    expect("Open timeline", bench.project.GetCurrentTimeline().GetUniqueId(), result["timeline"])
    start = clean.GetStartFrame()

    def places(kind):
        items = [i for n in range(1, clean.GetTrackCount(kind) + 1) for i in clean.GetItemListInTrack(kind, n) or []]
        return [(i.GetStart() - start, i.GetEnd() - start, i.GetSourceStartFrame()) for i in items]

    # The kept clips in their order without gaps. The last one has no sound. The other tracks are empty.
    expect("Video on the clean timeline", places("video"), [(0, 48, 0), (48, 96, 20), (96, 120, 0), (120, 144, 90)])
    expect("Audio on the clean timeline", [p[:2] for p in places("audio")], [(0, 48), (48, 96), (96, 120)])
    kept = ops.judged_items(clean)
    expect("Linked audio of each clip", [len(ops.linked_audio(i)) for i in kept], [1, 1, 1, 0])
    expect("Clip color of the skipped clip", kept[1].GetClipColor(), "Orange")
    expect("Speed of the second selected clip", kept[2].GetSpeed()["Percentage"], 200)
    expect("Timeline markers", clean.GetMarkers(), {})

    page = select_tool.session(result["timeline"])
    ids = [c["id"] for c in page["clips"]]
    expect("Decisions that carry over", page["decisions"], {ids[0]: "yes", ids[2]: "yes"})
    newer = select_tool.session(original.GetUniqueId())["newer"]
    expect("Newer version of the original", newer and newer["id"], result["timeline"])
    expect("Saved IDs of unfinished timelines", saved_ids(), [])
    expect("The original timeline", bench.snapshot(original), before)


@check("Names an unfinished timeline and keeps it out of the version numbers")
def names_unfinished_timelines(bench):
    original = bench.example()
    name = original.GetName()
    reject_first_clip(original)
    first, second = cut_off_creation(original), cut_off_creation(original)
    expect("Name of the first", first.GetName(), name + " v1 (unfinished)")
    expect("Name of the second", second.GetName(), name + " v1 (unfinished 2)")
    page = select_tool.session(original.GetUniqueId())
    expect("Next version", page["next"], name + " v1")
    expect("Newer version", page["newer"], None)
    result = create_as_page(original)
    expect("Name of the finished one", result["name"], name + " v1")
    expect("Saved IDs", saved_ids(), [first.GetUniqueId(), second.GetUniqueId()])


@check("Asks about an unfinished timeline, then deletes it")
def deletes_unfinished_timeline(bench):
    original = bench.example()
    bench.timeline("other", [])  # Resolve may open this one after the deletion, but the original should be open.
    reject_first_clip(original)
    before = bench.snapshot(original)
    left = cut_off_creation(original)
    left_id = left.GetUniqueId()
    expect("Open timeline after the stop", bench.project.GetCurrentTimeline().GetUniqueId(), left_id)
    page = select_tool.session(None)
    expect("Unfinished timelines", page["unfinished"], [{"id": left_id, "name": left.GetName()}])

    select_tool.answer_unfinished({"timeline": left_id, "answer": "delete"})
    expect("The unfinished timeline", bench.project.GetTimelineFromUniqueId(left_id), None)
    expect("Open timeline after the deletion", bench.project.GetCurrentTimeline().GetUniqueId(), original.GetUniqueId())
    expect("Unfinished timelines after the deletion", select_tool.session(None)["unfinished"], [])
    expect("Saved IDs", saved_ids(), [])
    expect("The original timeline", bench.snapshot(original), before)


@check("Finds an unfinished timeline whose ID was not saved")
def finds_unfinished_timeline_without_saved_id(bench):
    original = bench.example()
    reject_first_clip(original)

    def stop(*_):
        raise PythonStopped()

    remember, select_tool.remember_id = select_tool.remember_id, stop
    try:
        create_as_page(original)
    except PythonStopped:
        pass
    finally:
        select_tool.remember_id = remember
    left = ops.find_by_name(bench.project, original.GetName() + " v1 (unfinished)")
    page = select_tool.session(original.GetUniqueId())
    expect("Unfinished timelines", page["unfinished"], [{"id": left.GetUniqueId(), "name": left.GetName()}])
    expect("Whether another one may appear", page["look_again"], False)
    expect("Saved IDs", saved_ids(), [left.GetUniqueId()])


@check("Keeps an unfinished timeline and never asks about it again")
def keeps_unfinished_timeline(bench):
    original = bench.example()
    reject_first_clip(original)
    left_id = cut_off_creation(original).GetUniqueId()
    select_tool.answer_unfinished({"timeline": left_id, "answer": "keep"})
    expect("Unfinished timelines", select_tool.session(None)["unfinished"], [])
    expect("Saved IDs", saved_ids(), [])
    expect("Clips on the kept timeline", len(ops.judged_items(ops.get_timeline(bench.project, left_id))), 6)
    refuses_to_delete(bench, "a kept timeline", left_id)


def refuses_to_delete(bench, what, timeline_id):
    try:
        select_tool.answer_unfinished({"timeline": timeline_id, "answer": "delete"})
    except ops.ResolveError:
        pass
    else:
        raise AssertionError("Deleted %s" % what)
    expect("Still in the project: %s" % what, bool(bench.project.GetTimelineFromUniqueId(timeline_id)), True)


@check("Never offers to delete any other timeline")
def protects_other_timelines(bench):
    original = bench.example()
    reject_first_clip(original)
    left = cut_off_creation(original)
    left_id, name = left.GetUniqueId(), left.GetName()
    alike = bench.timeline("alike (unfinished)", [])
    refuses_to_delete(bench, "the original", original.GetUniqueId())
    refuses_to_delete(bench, "a timeline with such a name and no saved ID", alike.GetUniqueId())

    saved = select_tool.load_unfinished()
    select_tool.save_unfinished({left_id: dict(saved[left_id], project="another project")})
    expect("Unfinished timelines of another project", select_tool.session(None)["unfinished"], [])
    refuses_to_delete(bench, "an unfinished timeline of another project", left_id)
    select_tool.save_unfinished(saved)

    # Python may stop after the timeline got its final name and before the ID is removed.
    left.SetName(PREFIX + " finished v1")
    expect("Unfinished timelines with another name", select_tool.session(None)["unfinished"], [])
    refuses_to_delete(bench, "a timeline with a finished name", left_id)
    left.SetName(name)
    expect("Unfinished timelines at the end", [t["id"] for t in select_tool.session(None)["unfinished"]], [left_id])


@check("Deletes the new timeline if it differs from the original")
def deletes_a_wrong_timeline(bench):
    original = bench.example()
    reject_first_clip(original)
    before = [t.GetUniqueId() for t in ops.all_timelines(bench.project)]
    close_gaps = ops.close_gaps

    def close_gaps_badly(clean):
        close_gaps(clean)
        ops.judged_items(clean)[0].SetClipColor("Pink")

    ops.close_gaps = close_gaps_badly
    try:
        create_as_page(original)
    except ops.ResolveError as error:
        expect("Error", str(error), "The new timeline did not match your clips, so it was deleted.")
    else:
        raise AssertionError("A timeline with a wrong clip was accepted")
    finally:
        ops.close_gaps = close_gaps
    expect("Timelines", [t.GetUniqueId() for t in ops.all_timelines(bench.project)], before)
    expect("Saved IDs", saved_ids(), [])


@check("Creates nothing if the timeline changed since the page showed it")
def notices_a_changed_timeline(bench):
    original = bench.example()
    reject_first_clip(original)
    items = ops.judged_items(original)
    music = original.GetItemListInTrack("audio", 2)
    original.SetTrackLock("audio", 2, False)
    changes = [
        ("a clip got a new speed", lambda: items[6].SetSpeed({"Percentage": 200.0})),
        ("a clip was moved", lambda: original.MoveItems([items[5]], {"startFrame": items[5].GetStart() + 96}, False)),
        ("a clip was deleted", lambda: original.DeleteClips(ops.with_audio([items[1]]), False)),
        ("the music was deleted", lambda: original.DeleteClips(music, False)),
    ]
    for what, change in changes:
        page = select_tool.session(original.GetUniqueId())
        ops.open_timeline(bench.project, original)
        if not change():
            raise Stop("Resolve could not change the test timeline: %s" % what)
        count = bench.project.GetTimelineCount()
        expect("Answer after %s" % what, create_as_page(original, page), {"changed": True})
        expect("Timelines after %s" % what, bench.project.GetTimelineCount(), count)
        expect("Saved IDs", saved_ids(), [])
    page = select_tool.session(original.GetUniqueId())
    expect("Clips and other items now", (len(page["clips"]), page["others"]), (6, 1))
    expect("Clips kept with the new list", create_as_page(original, page)["kept"], 5)


@check("Follows the edits of a timeline and keeps the ID of each clip")
def follows_edits(bench):
    timeline = bench.example()
    timeline_id, first = timeline.GetUniqueId(), timeline.GetStartFrame()
    timelines = {bench.project.GetUniqueId(): timeline_id}
    page = select_tool.session(timeline_id)
    names = {clip["id"]: "clip %d" % (n + 1) for n, clip in enumerate(page["clips"])}
    items = ops.judged_items(timeline)

    def check():
        return select_tool.resolve_state(timelines)["list_id"]

    def place(clip):
        return names.get(clip["id"], "new"), clip["start"], clip["source"]

    shown = {n: (n, start, source) for n, start, source in map(place, page["clips"])}
    expect("The list without an edit", check(), page["list_id"])
    # What each edit does, then the places of the clips that it changes. None is a clip that is gone.
    edits = [
        ("the end of clip 1 was trimmed", lambda: items[0].SetEnd(first + 40), {"clip 1": ("clip 1", 0, [0, 40])}),
        ("the start of clip 4 was trimmed", lambda: items[3].SetStart(first + 150), {"clip 4": ("clip 4", 150, [16, 34])}),
        ("clip 6 was moved", lambda: timeline.MoveItems([items[5]], {"startFrame": first + 312}, False), {"clip 6": ("clip 6", 312, [90, 114])}),
        ("clip 7 got a new speed", lambda: items[6].SetSpeed({"Percentage": 200.0}), {"clip 7": ("clip 7", 240, [30, 120])}),  # Up to the end of its film.
        (
            "clip 2 was moved over the middle of clip 3, which splits it",
            lambda: timeline.MoveItems([items[1]], {"startFrame": first + 84}, False),
            {"clip 3": ("clip 3", 72, [20, 32]), "clip 2": ("clip 2", 84, [60, 84]), "new": ("new", 108, [56, 68])},
        ),
        ("clip 5 was removed", lambda: timeline.DeleteClips(ops.with_audio([items[4]]), False), {"clip 5": None}),
    ]
    last = page["list_id"]
    for what, edit, changes in edits:
        ops.open_timeline(bench.project, timeline)
        if not edit():
            raise Stop("Resolve could not edit the test timeline: %s" % what)
        found = check()
        expect("The list is another one after %s" % what, found != last, True)
        edited = select_tool.edited_clips(timeline_id)
        expect("The list that the page gets after %s" % what, edited["list_id"], found)
        shown.update(changes)
        expect("Clips after %s" % what, [place(c) for c in edited["clips"]], sorted(filter(None, shown.values()), key=lambda c: c[1]))
        last = found


@check("Tells a deleted timeline from a renamed one and from one of another project")
def notices_a_deleted_timeline(bench):
    project_id, pool = bench.project.GetUniqueId(), bench.project.GetMediaPool()
    second = bench.timeline("second", [dict(at=0, start=0, frames=24)])
    timeline = bench.example()
    timeline_id = timeline.GetUniqueId()
    timelines = {"another project": "another timeline", project_id: timeline_id}
    shown = select_tool.resolve_state(timelines)
    expect("The timeline of the open project", (shown["project"], shown["timeline"], "deleted" in shown), (project_id, timeline_id, False))
    timeline.SetName(PREFIX + " renamed")
    expect("After it was renamed", select_tool.resolve_state(timelines), shown)
    ops.open_timeline(bench.project, second)
    expect("After another one was opened", select_tool.resolve_state(timelines), shown)
    expect("With a timeline of another project only", select_tool.resolve_state({"another project": timeline_id}), {"state": "ready", "project": project_id})
    for what, gone, state in (("it was deleted", timeline, "ready"), ("the last one was deleted", second, "no timeline")):
        if not pool.DeleteTimelines([gone]):
            raise Stop("Resolve could not delete a test timeline.")
        expect("After " + what, select_tool.resolve_state(timelines), {"state": state, "project": project_id, "timeline": timeline_id, "deleted": True})


@check("Makes new still frames for a trimmed clip and keeps the old ones for an undo")
def still_frames_follow_a_trim(bench):
    timeline = bench.example()
    timeline_id, item = timeline.GetUniqueId(), ops.judged_items(timeline)[0]
    before = select_tool.clip_key(select_tool.session(timeline_id)["clips"][0])
    old = select_tool.strip(timeline_id, before)
    if not item.SetEnd(timeline.GetStartFrame() + 24):
        raise Stop("Resolve could not trim a clip of the test timeline.")
    after = select_tool.clip_key(select_tool.edited_clips(timeline_id)["clips"][0])
    expect("Clip of the new frames", select_tool.strip(timeline_id, after)["key"], after)
    expect("Clip IDs", after.split(":")[0], before.split(":")[0])
    expect("The new frames are other pictures", select_tool.strips[after][0] != select_tool.strips[before][0], True)
    expect("The old frames", select_tool.strip(timeline_id, before), old)


def times_the_check(bench, timeline):
    """How long the 2 second check and the update after an edit take, and how long they make still frames wait."""
    timeline_id = timeline.GetUniqueId()
    keys = iter([select_tool.clip_key(c) for c in select_tool.session(timeline_id)["clips"]])

    def seconds(action):
        started = time.monotonic()
        action()
        return time.monotonic() - started

    def frames():
        return seconds(lambda: select_tool.strip(timeline_id, next(keys)))

    alone = [frames() for _ in range(10)]
    bench.say("Still frames alone: %.2f seconds, at most %.2f." % (statistics.median(alone), max(alone)))
    for what, action in (
        ("The check", lambda: select_tool.resolve_state({bench.project.GetUniqueId(): timeline_id})),
        ("The update after an edit", lambda: select_tool.edited_clips(timeline_id)),
    ):
        took = statistics.median(seconds(action) for _ in range(5))
        waits = []
        for _ in range(3):
            thread = threading.Thread(target=action)
            thread.start()
            while thread.is_alive():
                waits.append(frames())
            thread.join()
        bench.say("%s: %.2f seconds. Still frames meanwhile: %.2f seconds, at most %.2f." % (what, took, statistics.median(waits), max(waits)))
        if max(waits) > 1:
            raise AssertionError("Still frames waited %.2f seconds for: %s" % (max(waits), what))


def times_a_long_timeline(bench, count):
    """This is not a normal check, because it is slow. The option --clips runs it."""
    original = bench.long_timeline(count)
    times_the_check(bench, original)
    rejected = [i.GetUniqueId() for i in ops.judged_items(original)[::3]]
    for clip in rejected:
        select_tool.decide({"timeline": original.GetUniqueId(), "clip": clip, "value": "no"})
    before = bench.snapshot(original)
    page = select_tool.session(original.GetUniqueId())
    started = time.monotonic()
    clean = ops.get_timeline(bench.project, create_as_page(original, page)["timeline"])
    took = time.monotonic() - started
    bench.say("Creating the clean timeline took %.1f seconds: %d clips, %d rejected." % (took, count, len(rejected)))
    expect("Clips on the clean timeline", len(ops.judged_items(clean)), count - len(rejected))
    expect("Gaps on the clean timeline", ops.find_gaps(clean), [])
    expect("The original timeline", bench.snapshot(original), before)


@check("Opens a film with another name and deletes only its entry in the project")
def opens_a_film(bench):
    path = bench.film_path.with_name("holiday.mov")
    path.write_bytes(bench.film_path.read_bytes())
    clips = ops.judged_items(bench.films_timeline([path]))
    expect("Clips from the film", [ops.source_range(c) for c in clips], [[24, 96]])
    expect("Things that the next run would refuse", foreign_items(bench.project), [])
    bench.empty()
    expect("The test project is empty", is_empty(bench.project), True)
    expect("The film is still there", path.is_file(), True)


# --- What the checks work with --------------------------------------------


class Bench:
    """The open test project, its generated media, and helpers to build timelines in it."""

    def __init__(self, resolve, manager, project, folder):
        self.resolve = resolve
        self.manager = manager
        self.project = project
        self.project_id = project.GetUniqueId()
        self.film_path = folder / (PREFIX + " film.mov")
        self.music_path = folder / (PREFIX + " music.wav")
        write_film(self.film_path)
        write_music(self.music_path)
        self.film = self.music = None
        self.checked = set()

    @staticmethod
    def say(text):
        print("      " + text, flush=True)

    def require(self, kind, thing):
        """Fail with the names of the functions that this object does not have."""
        expect("Functions that Resolve does not have on %s" % kind, ops.missing_functions(kind, thing), [])
        self.checked.add(kind)

    def assert_open(self):
        """Another project may have been opened by hand while the script runs."""
        current = self.manager.GetCurrentProject()
        if not current or current.GetUniqueId() != self.project_id:
            raise Stop("The test project is no longer open in Resolve, so the script stopped.")
        self.project = current  # After a visit to another project, the old object answers None to every call.

    def import_media(self):
        pool = self.project.GetMediaPool()
        found = pool.ImportMedia([str(self.film_path), str(self.music_path)]) or []
        media = {i.GetName(): i for i in found}
        self.film, self.music = media.get(self.film_path.name), media.get(self.music_path.name)
        if not self.film or not self.music:
            raise Stop("Resolve could not import the generated test clips.")

    def empty(self):
        """Delete everything the script made in the test project."""
        self.assert_open()
        self.require("Resolve", self.resolve)
        self.require("ProjectManager", self.manager)
        self.require("Project", self.project)
        pool = self.project.GetMediaPool()
        self.require("MediaPool", pool)
        timelines = ops.all_timelines(self.project)
        if timelines and not pool.DeleteTimelines(timelines):
            raise Stop("Resolve could not delete the timelines in the test project.")
        root = pool.GetRootFolder()
        clips = root.GetClipList()
        folders = [f for f in root.GetSubFolderList() if f.GetName().startswith(PREFIX)]
        # Both calls take media out of the project only. The files stay.
        if (clips and not pool.DeleteClips(clips)) or (folders and not pool.DeleteFolders(folders)):
            raise Stop("Resolve could not delete the test clips in the test project.")

    def films_timeline(self, paths):
        """A new open timeline with about 3 seconds from the middle of each film, and gaps between them.

        The films keep their own names, so they go into a folder with the prefix. The next run then
        takes them for its own and deletes them, also if this run is cut off during the import.
        """
        self.assert_open()
        pool = self.project.GetMediaPool()
        folder = pool.AddSubFolder(pool.GetRootFolder(), PREFIX + " films")
        if not folder or not pool.SetCurrentFolder(folder) or pool.GetCurrentFolder().GetUniqueId() != folder.GetUniqueId():
            raise Stop("Resolve could not make a folder for the films in the test project.")
        places = []
        for path in paths:
            found = pool.ImportMedia([str(path)]) or []
            if not found:
                raise Stop("Resolve could not import %s." % path)
            properties = found[0].GetClipProperty()
            if not properties.get("Type", "").startswith("Video"):
                raise Stop("Resolve finds no video in %s." % path)
            frames, rate = int(properties["Frames"]), float(properties["FPS"])
            length = min(frames, round(3 * rate))
            places.append(dict(at=len(places) * 4 * FPS, start=(frames - length) // 2, frames=length, media=found[0]))
        return self.timeline("films", places)

    def timeline(self, name, places):
        """A new open timeline from dicts with at, start and frames, and maybe track, kind and media.

        Kind 1 is only the picture and kind 2 is only the sound.
        """
        self.assert_open()
        timeline = self.project.GetMediaPool().CreateEmptyTimeline("%s %s" % (PREFIX, name))
        if not timeline:
            raise Stop("Resolve could not create a test timeline.")
        self.require("Timeline", timeline)
        ops.open_timeline(self.project, timeline)
        for kind in ("video", "audio"):
            while timeline.GetTrackCount(kind) < 2:
                timeline.AddTrack(kind, *(["stereo"] if kind == "audio" else []))
        rows = []
        for place in places:
            row = {
                "mediaPoolItem": place.get("media", self.film),
                "startFrame": place["start"],
                "endFrame": place["start"] + place["frames"],
                "recordFrame": timeline.GetStartFrame() + place["at"],
                "trackIndex": place.get("track", 1),
            }
            if "kind" in place:
                row["mediaType"] = place["kind"]
            rows.append(row)
        if rows:
            added = self.project.GetMediaPool().AppendToTimeline(rows) or []
            if len(added) < len(rows):
                raise Stop("Resolve could not build the test timeline.")
            self.require("TimelineItem", added[0])
        return timeline

    def long_timeline(self, count):
        return self.timeline("long", [dict(at=n * 24, start=n % 90, frames=24) for n in range(count)])

    def example(self):
        """Seven clips with two gaps, clip 5 at double speed and clip 6 without sound, plus a video clip on track 2 and locked music on audio track 2.

        Clip:    1      2      3        gap      4        gap      5        6        7
        Frames:  0-48   48-72  72-120   120-144  144-168  168-192  192-216  216-240  240-288
        """
        timeline = self.timeline(
            "example",
            [
                dict(at=0, start=0, frames=48),
                dict(at=48, start=60, frames=24),
                dict(at=72, start=20, frames=48),
                dict(at=144, start=10, frames=24),
                dict(at=192, start=0, frames=24),
                dict(at=216, start=90, frames=24, kind=1),
                dict(at=240, start=30, frames=48),
                dict(at=60, start=0, frames=36, track=2, kind=1),
                dict(at=12, start=0, frames=260, track=2, kind=2, media=self.music),
            ],
        )
        items = ops.judged_items(timeline)
        done = [
            items[4].SetSpeed({"Percentage": 200.0}),
            items[2].SetClipColor("Orange"),
            items[2].AddMarker(5, "Blue", "On the clip", "", 1),
            items[2].SetCDL({"NodeIndex": 1, "Slope": "1.2 1 1", "Offset": "0 0 0", "Power": "1 1 1", "Saturation": "0.5"}),
            timeline.AddMarker(100, "Red", "On the timeline", "", 1),
            timeline.SetTrackLock("audio", 2, True),
        ]
        if not all(done):
            raise Stop("Resolve could not prepare the test timeline: %r" % done)
        return timeline

    def snapshot(self, timeline):
        """Everything that must stay the same on the original timeline."""
        ops.open_timeline(self.project, timeline)
        return {
            "name": timeline.GetName(),
            "start": timeline.GetStartFrame(),
            "markers": timeline.GetMarkers(),
            "clips": ops.fingerprints(self.project, timeline),
            "tracks": {
                (kind, n): (
                    timeline.GetIsTrackLocked(kind, n),
                    timeline.GetIsTrackEnabled(kind, n),
                    [
                        (i.GetUniqueId(), i.GetName(), i.GetStart(), i.GetEnd(), i.GetSourceStartFrame(), i.GetSourceEndFrame())
                        for i in timeline.GetItemListInTrack(kind, n) or []
                    ],
                )
                for kind in ("video", "audio", "subtitle")
                for n in range(1, timeline.GetTrackCount(kind) + 1)
            },
        }


def tone(pitch, seconds, channels):
    """A quiet sine tone with 16-bit samples. The pitch is a whole number, so each second is the same."""
    second = b"".join(struct.pack("<h", int(800 * math.sin(2 * math.pi * pitch * n / SOUND_RATE))) * channels for n in range(SOUND_RATE))
    return second * seconds


def write_music(path):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(SOUND_RATE)
        out.writeframes(tone(220, 15, 2))


def write_film(path, width=320, height=180, frames=120):
    """A QuickTime film, uncompressed 4:2:2 with a quiet mono tone. A white bar moves right, and the rest gets brighter."""
    rate = SOUND_RATE

    def frame(n):
        # Two pixels at a time. The bar is 32 pixels wide and moves 4 pixels in each frame.
        row = b"".join(bytes((128, y, 128, y)) for y in (235 if (x - 2 * n) % 160 < 16 else 20 + n for x in range(width // 2)))
        return row * height

    video = b"".join(frame(n) for n in range(frames))
    audio = tone(440, frames // FPS, 1)

    def atom(kind, *parts):
        body = b"".join(parts)
        return struct.pack(">I4s", len(body) + 8, kind) + body

    def full(kind, *parts):
        return atom(kind, bytes(4), *parts)

    matrix = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    seconds = frames // FPS
    first = 8 + 12 + 8  # the ftyp atom and the mdat header come before the first frame

    def track(number, is_video, scale, samples, size, offset, header, entry):
        length = seconds * scale
        table = atom(
            b"stbl",
            full(b"stsd", struct.pack(">I", 1), entry),
            full(b"stts", struct.pack(">III", 1, samples, length // samples)),
            full(b"stsc", struct.pack(">IIII", 1, 1, samples, 1)),
            full(b"stsz", struct.pack(">II", size, samples)),
            full(b"stco", struct.pack(">II", 1, offset)),
        )
        data = atom(b"dinf", full(b"dref", struct.pack(">I", 1), atom(b"url ", b"\0\0\0\1")))
        shape = struct.pack(">II", width << 16, height << 16) if is_video else bytes(8)
        return atom(
            b"trak",
            atom(
                b"tkhd",
                struct.pack(">IIIIII", 7, 0, 0, number, 0, seconds * 600),
                bytes(8),
                struct.pack(">HHHH", 0, 0, 0 if is_video else 0x100, 0),
                matrix,
                shape,
            ),
            atom(
                b"mdia",
                full(b"mdhd", struct.pack(">IIIIHH", 0, 0, scale, length, 0, 0)),
                full(b"hdlr", b"mhlr", b"vide" if is_video else b"soun", bytes(13)),
                atom(b"minf", header, data, table),
            ),
        )

    picture = atom(
        b"2vuy",
        bytes(6),
        struct.pack(">HHHIIIHHIIIH", 1, 0, 0, 0, 0, 0, width, height, 72 << 16, 72 << 16, 0, 1),
        bytes(32),
        struct.pack(">Hh", 16, -1),
    )
    sound = atom(b"sowt", bytes(6), struct.pack(">HHHIHHHHI", 1, 0, 0, 0, 1, 16, 0, 0, rate << 16))
    movie = atom(
        b"moov",
        full(b"mvhd", struct.pack(">IIIIIH", 0, 0, 600, seconds * 600, 0x10000, 0x100), bytes(10), matrix, bytes(24), struct.pack(">I", 3)),
        track(1, True, FPS, frames, width * height * 2, first, atom(b"vmhd", b"\0\0\0\1", bytes(8)), picture),
        track(2, False, rate, len(audio) // 2, 2, first + len(video), full(b"smhd", bytes(4)), sound),
    )
    path.write_bytes(atom(b"ftyp", b"qt  ", bytes(4), b"qt  ") + atom(b"mdat", video, audio) + movie)


# --- Switching projects ---------------------------------------------------


class Stop(Exception):
    """The script cannot go on."""


def live_save_is_on():
    """With Live Save, Resolve writes every change at once, so an open project has nothing unsaved.

    Without it, LoadProject writes the unsaved changes of the open project to disk without asking.
    Resolve updates this file as soon as the preferences are saved. Both were seen in version 21.2.2.
    """
    try:
        return "<IsProjectLiveSaveEnabled>true</IsProjectLiveSaveEnabled>" in PREFERENCES.read_text()
    except OSError:
        return False


def is_empty(project):
    root = project.GetMediaPool().GetRootFolder()
    return not project.GetTimelineCount() and not root.GetClipList() and not root.GetSubFolderList()


def is_new_and_empty(manager, project):
    """Whether it is empty and was never saved, as the project that Resolve opens when it starts."""
    return is_empty(project) and not is_in_any_folder(manager, project.GetName())


def reason_to_stay(manager, project):
    """Why the script must not switch away from this project, or None if it is safe."""
    if project.IsRenderingInProgress():
        return "It is rendering."
    saved = manager.GetProjectAttributesInCurrentFolder().get(project.GetName())
    if not saved:
        # Resolve does not keep an empty project that was never saved, and nothing is lost with it.
        if is_new_and_empty(manager, project):
            return None
        return "It was never saved, or it is in another folder of the Project Manager."
    if saved.get("liveCollaborationMode") != "single_user":
        return "Other people can work in it."
    if not live_save_is_on():
        return "Live Save is off in Resolve's preferences, so it may have changes that are not saved."
    return None


def load(manager, name):
    """The project with this name, open, or None. Resolve raises or returns None if there is no such project."""
    try:
        manager.LoadProject(name)
    except Exception:
        return None
    project = manager.GetCurrentProject()
    return project if project and project.GetName() == name else None


def folder_path(manager):
    """Names of the open Project Manager folder and its parents, from the top. The same folder is open afterwards."""
    names = []
    while manager.GetCurrentFolder():
        names.insert(0, manager.GetCurrentFolder())
        if not manager.GotoParentFolder():
            break
    open_folder(manager, names)
    return names


def open_folder(manager, names):
    manager.GotoRootFolder()
    for name in names:
        if not manager.OpenFolder(name):
            raise Stop("Resolve could not open the folder '%s' in the Project Manager." % name)


def is_in_any_folder(manager, name):
    """Whether a saved project has this name. The same folder is open afterwards."""
    before = folder_path(manager)
    paths = [[]]
    found = False
    while paths and not found:
        path = paths.pop()
        open_folder(manager, path)
        found = name in manager.GetProjectListInCurrentFolder()
        paths += [path + [folder] for folder in manager.GetFolderListInCurrentFolder()]
    open_folder(manager, before)
    return found


def is_other_project(project):
    """Whether this script made it as the other project. The name alone does not say that."""
    if not project or project.GetName() != OTHER_PROJECT or not OTHER_PROJECT_ID.exists():
        return False
    return json.loads(OTHER_PROJECT_ID.read_text()) == project.GetUniqueId()


def make_other_project(manager):
    """A new open project next to the test project. Call remove_other_project at the end, whatever happens."""
    current = manager.GetCurrentProject()
    if current.GetName() != TEST_PROJECT:
        raise Stop("The test project is no longer open in Resolve, so the script stopped.")
    manager.GotoRootFolder()
    reason = reason_to_stay(manager, current)
    if reason:
        raise Stop("The script does not switch away from the test project. %s" % reason)
    if OTHER_PROJECT in manager.GetProjectListInCurrentFolder():
        raise Stop("There is a project '%s' that this script did not make, so it stays. Rename or delete it yourself." % OTHER_PROJECT)
    project = manager.CreateProject(OTHER_PROJECT)
    if not project:
        raise Stop("Resolve could not create the other test project.")
    OTHER_PROJECT_ID.parent.mkdir(exist_ok=True)
    OTHER_PROJECT_ID.write_text(json.dumps(project.GetUniqueId()))
    if not project.SetSettings({"timelineFrameRate": str(FPS)}):
        raise Stop("Resolve could not set the frame rate of the other test project.")
    return project


def remove_other_project(manager):
    """Delete the other project if this script made it, also in an earlier run. The test project is open afterwards.

    Call it with the test project or the other project open.
    """
    if not OTHER_PROJECT_ID.exists():
        return
    manager.GotoRootFolder()
    project = manager.GetCurrentProject()
    if not is_other_project(project):
        if project.GetName() != TEST_PROJECT:
            raise Stop("The project '%s' was opened meanwhile, so it stays open." % project.GetName())
        # An ID can only be read from an open project.
        saved = OTHER_PROJECT in manager.GetProjectListInCurrentFolder()
        project = load(manager, OTHER_PROJECT) if saved else None
        if saved and not project:
            raise Stop("Resolve could not open the project '%s' to delete it. The next run tries again." % OTHER_PROJECT)
    made_here, foreign = is_other_project(project), foreign_items(project) if project else []
    if not load(manager, TEST_PROJECT):
        raise Stop("Resolve could not open the test project again.")
    if made_here and not foreign:
        manager.CloseProject(project)  # Resolve does not delete a project that is in its memory.
        manager.GotoRootFolder()  # Another folder may hold a project with the same name.
        if OTHER_PROJECT in manager.GetProjectListInCurrentFolder() and not manager.DeleteProject(OTHER_PROJECT):
            raise Stop("Resolve could not delete the project '%s'. The next run tries again." % OTHER_PROJECT)
    OTHER_PROJECT_ID.unlink()
    if made_here and foreign:
        raise Stop("The project '%s' stays, because it holds things this script did not make: %s" % (OTHER_PROJECT, ", ".join(foreign)))


def reopen(manager):
    """Open the test project as --hold left it, after a restart of Resolve."""
    manager.GotoRootFolder()
    if TEST_PROJECT not in manager.GetProjectListInCurrentFolder():
        raise Stop("There is no test project. Start with --hold.")
    return open_test_project(manager)


class Previous:
    """The project, its folder, the timeline and the page that were open before."""

    def __init__(self, resolve, manager, project):
        self.resolve, self.manager = resolve, manager
        self.name, self.id = project.GetName(), project.GetUniqueId()
        self.folder = folder_path(manager)
        self.was_saved = self.name in manager.GetProjectListInCurrentFolder()
        timeline = project.GetCurrentTimeline()
        self.timeline = timeline and timeline.GetUniqueId()
        self.page = resolve.GetCurrentPage()

    def go_back(self):
        """Open it again. The answer says what is open now."""
        opened = "The test project is still open." if self.name == TEST_PROJECT else "The project '%s' is open again." % self.name
        current = self.manager.GetCurrentProject()
        if current and current.GetUniqueId() != self.id and current.GetName() != TEST_PROJECT and not is_other_project(current):
            # Opened by hand during the run. Switching away could write its unsaved changes to disk.
            raise Stop("The project '%s' was opened meanwhile, so it stays open." % current.GetName())
        if not current or current.GetUniqueId() != self.id:
            # LoadProject looks only in the open folder, and the open folder can change while the checks run.
            open_folder(self.manager, self.folder)
            project = load(self.manager, self.name)
            if not project and not self.was_saved:
                project = self.manager.CreateProject(self.name)
                opened = "The project '%s' was empty and never saved, so a new empty one with that name is open." % self.name
            elif not project or project.GetUniqueId() != self.id:
                raise Stop("Could not open your project '%s' again. Open it in Resolve yourself." % self.name)
            timeline = project.GetCurrentTimeline()
            if self.timeline and (not timeline or timeline.GetUniqueId() != self.timeline):
                ops.open_timeline(project, ops.get_timeline(project, self.timeline))
        if self.page and self.resolve.GetCurrentPage() != self.page:
            self.resolve.OpenPage(self.page)
        return opened


def foreign_items(project):
    """Names of the things in the media pool that this script did not make."""
    root = project.GetMediaPool().GetRootFolder()
    return [i.GetName() for i in root.GetClipList() + root.GetSubFolderList() if not i.GetName().startswith(PREFIX)]


def open_test_project(manager):
    current = manager.GetCurrentProject()
    if current.GetName() != TEST_PROJECT and not is_other_project(current):
        reason = reason_to_stay(manager, current)
        if reason:
            raise Stop(
                "The project '%s' is open and the script does not switch away from it. %s\n"
                "Nothing was changed. Save your work, open a new empty project, then run this again."
                % (current.GetName(), reason)
            )
    manager.GotoRootFolder()
    exists = TEST_PROJECT in manager.GetProjectListInCurrentFolder()
    project = load(manager, TEST_PROJECT) if exists else manager.CreateProject(TEST_PROJECT)
    if not project:
        raise Stop("Resolve could not open the test project.")
    foreign = foreign_items(project)
    if foreign:
        raise Stop("The project '%s' holds things this script did not make: %s" % (TEST_PROJECT, ", ".join(foreign)))
    if not exists and not project.SetSettings({"timelineFrameRate": str(FPS)}):
        raise Stop("Resolve could not set the frame rate of the test project.")
    return project


def connect():
    """Resolve and its Project Manager. Fails with the usual message if Resolve cannot be reached."""
    ops.get_project()
    import DaVinciResolveScript as dvr

    resolve = dvr.scriptapp("Resolve")
    return resolve, resolve.GetProjectManager()


def was_stopped(manager):
    """Whether this object is from a Resolve that has quit or is about to. It stays useless when Resolve runs again."""
    try:
        return manager.GetCurrentProject() is None  # A Resolve that was about to quit once answered None to every call.
    except TypeError:
        return True


def clean_up(bench, before):
    """Empty the test project and go back to the project that was open before, also after a restart of Resolve.

    The answer says what is open now.
    """
    restarted = was_stopped(bench.manager)
    if restarted:
        try:
            resolve, manager = connect()
        except ops.ResolveError:
            raise Stop(
                "Resolve is closed, so the test timelines are still in the project '%s'. "
                "The next run of this script deletes them." % TEST_PROJECT
            )
        current = manager.GetCurrentProject()
        ours = current.GetName() == TEST_PROJECT or is_other_project(current)
        if not ours and not is_new_and_empty(manager, current):
            before = Previous(resolve, manager, current)  # Opened by hand after the restart.
        bench.resolve, bench.manager = before.resolve, before.manager = resolve, manager
    try:
        if restarted or is_other_project(bench.manager.GetCurrentProject()):
            bench.project = open_test_project(bench.manager)
        remove_other_project(bench.manager)
        bench.empty()
    finally:
        opened = before.go_back()
    return opened


def run_checks(bench, selected):
    failed = 0
    for title, function in selected:
        try:
            bench.empty()
            select_tool.save_unfinished({})
            bench.import_media()
            function(bench)
        except Stop:
            raise
        except Exception as error:
            failed += 1
            print("FAIL  %s" % title)
            text = str(error) if isinstance(error, AssertionError) else traceback.format_exc().strip()
            bench.say(text.replace("\n", "\n      "))
        else:
            print("ok    %s" % title, flush=True)
    return failed


def try_file(bench, path, code):
    """Run the code of this file in the empty test project. It finds bench, ops and select_tool. The answer is whether it failed."""
    bench.empty()
    select_tool.save_unfinished({})
    bench.import_media()
    failed = False
    try:
        exec(code, {"__name__": "__main__", "__file__": str(path), "bench": bench, "ops": ops, "select_tool": select_tool})
    except (Exception, SystemExit):
        failed = True
        print("FAIL  %s" % path.name)
        bench.say(traceback.format_exc().strip().replace("\n", "\n      "))
    if was_stopped(bench.manager):
        failed = True
        print("FAIL  Resolve stopped answering while %s ran. Do not trust what it printed after that." % path.name, flush=True)
    return failed


def visit_other_project(bench, seconds):
    """Go through what the app can meet in another project, then back to the test project. Each step lasts this long.

    To add a step, change something in Resolve and call step with what is open then. Use other.timeline and the other
    functions of Bench for the other project.
    """

    def step(text):
        print("%s  %s" % (time.strftime("%H:%M:%S"), text), flush=True)
        time.sleep(seconds)

    step("'%s example' is open in the test project." % PREFIX)
    folder = bench.film_path.parent / "other"
    folder.mkdir()
    other = Bench(bench.resolve, bench.manager, make_other_project(bench.manager), folder)
    step("The project '%s' is open without a timeline." % OTHER_PROJECT)
    other.import_media()
    other.timeline("other", [dict(at=n * 24, start=n * 24, frames=24) for n in range(4)])
    step("'%s other' is open in that project." % PREFIX)
    remove_other_project(bench.manager)
    print("%s  The test project is open again and the other one is deleted." % time.strftime("%H:%M:%S"), flush=True)


def hold(bench, clips=None, films=None, other_project=None):
    """Leave timelines open to try the app by hand, until Control-C or kill.

    With clips, it is one timeline of that length. With films, it is one timeline with a part of each.
    With other_project, it first goes to another project and back, with that many seconds for each step.
    """
    # A process in the background of a shell ignores Control-C, so set both signals.
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, signal.default_int_handler)
    try:
        bench.empty()
        if films:
            bench.films_timeline(films)
            ready = "'%s films' is open, with a part of each film." % PREFIX
        elif clips:
            bench.import_media()
            bench.long_timeline(clips)
            ready = "'%s long' with %d clips is open." % (PREFIX, clips)
        else:
            bench.import_media()
            bench.timeline("second", [dict(at=n * 24, start=n * 24, frames=24) for n in range(3)])
            ops.open_timeline(bench.project, bench.example())
            if other_project:
                visit_other_project(bench, other_project)
            ready = "'%s example' is open and '%s second' is ready." % (PREFIX, PREFIX)
        print(ready + " Press Control-C to delete the test timelines and go back.", flush=True)
        while True:
            signal.pause()
    except KeyboardInterrupt:
        print("\nGoing back.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hold", action="store_true", help="only open timelines to try the app by hand, until Control-C")
    parser.add_argument("--only", metavar="TEXT", help="run only the checks with this text in their title")
    parser.add_argument("--clips", type=int, metavar="N", help="only time a clean timeline from N clips, or with --hold, open a timeline with N clips")
    parser.add_argument("--film", action="append", type=Path, metavar="PATH", help="with --hold, open a timeline with about 3 seconds of this film instead. Repeat it for more films. They are only read")
    parser.add_argument("--other-project", type=int, nargs="?", const=20, metavar="SECONDS", help="with --hold, first open a second test project without a timeline, then with one, then go back and delete it. Each step lasts 20 seconds or as long as you say")
    parser.add_argument("--try", dest="file", type=Path, metavar="FILE", help="only run this Python file in the test project. It finds bench, ops and select_tool")
    parser.add_argument("--reopen", action="store_true", help="only open the test project again after a restart of Resolve, while --hold waits")
    args = parser.parse_args()
    if args.other_project is not None and (args.other_project < 1 or not args.hold or args.clips or args.film):
        parser.error("--other-project works only with --hold, without --clips and --film, and from 1 second")
    if args.reopen and len(sys.argv) > 2:
        parser.error("--reopen works only alone")
    if args.file and len(sys.argv) > (2 if "=" in sys.argv[1] else 3):
        parser.error("--try works only alone")
    if args.film and (args.clips or not args.hold):
        parser.error("--film works only with --hold and without --clips")
    films = list(dict.fromkeys(path.absolute() for path in args.film or []))
    for path in films:
        if not path.is_file():
            sys.exit("There is no file at %s. Nothing was changed." % path)
    code = None
    if args.file:
        try:
            code = compile(args.file.read_bytes(), str(args.file), "exec")
        except (OSError, SyntaxError, ValueError) as error:
            sys.exit("%s cannot run: %s. Nothing was changed." % (args.file, error))
    selected = [c for c in checks if not args.only or args.only.lower() in c[0].lower()]
    if args.clips:
        selected = [("Creates a clean timeline from %d clips" % args.clips, lambda b: times_a_long_timeline(b, args.clips))]
    if not selected:
        sys.exit("No check has '%s' in its title." % args.only)

    try:
        resolve, manager = connect()
        print("DaVinci Resolve %s" % resolve.GetVersionString())
        if args.reopen:
            timeline = reopen(manager).GetCurrentTimeline()
            print("The test project is open%s." % (" with '%s'" % timeline.GetName() if timeline else " without a timeline"))
            return
        if is_other_project(manager.GetCurrentProject()):  # A run that was cut off left it open.
            open_test_project(manager)
            print("An earlier run left '%s' open, so the test project stays open afterwards." % OTHER_PROJECT, flush=True)
        elif manager.GetCurrentProject().GetName() == TEST_PROJECT:
            print("The test project was already open, so it stays open afterwards.", flush=True)
        before = Previous(resolve, manager, manager.GetCurrentProject())
        with tempfile.TemporaryDirectory() as folder:
            select_tool.DATA = Path(folder)  # decisions of the test timelines do not belong in data/
            bench = None
            try:
                open_test_project(manager)
                remove_other_project(manager)  # One that a run left when it was cut off.
                bench = Bench(resolve, manager, manager.GetCurrentProject(), Path(folder))
                if args.file:
                    failed = try_file(bench, args.file, code)
                elif args.hold:
                    hold(bench, args.clips, films, args.other_project)
                else:
                    failed = run_checks(bench, selected)
            finally:
                # A second Control-C would leave the test project open.
                signal.signal(signal.SIGINT, signal.SIG_IGN)
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
                if bench:
                    opened = clean_up(bench, before)
                else:
                    before.go_back()
    except (Stop, AssertionError, ops.ResolveError) as error:
        sys.exit("STOPPED  %s" % error)
    except TypeError as error:
        if not ops.is_from_stopped_resolve(error):
            raise
        sys.exit("STOPPED  Resolve closed while the script was using it. The test timelines are deleted.")
    if args.hold:
        print(opened)
        return
    if args.file:
        sys.exit(1 if failed else 0)
    print("%d of %d checks passed." % (len(selected) - failed, len(selected)))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
