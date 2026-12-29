"""Everything that talks to DaVinci Resolve. Callers must hold LOCK."""
import base64
import re
import sys
import threading

sys.path.append("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules")

LOCK = threading.RLock()


# Every Resolve function that this file and select_tool.py use, by the kind of object that has it.
# test_server.py fails if the code uses a function that is not listed here. The app checks that Resolve has them all, and
# test_resolve.py does too.
REQUIRED_FUNCTIONS = {
    "Resolve": ["GetProjectManager", "IsStudio"],
    "ProjectManager": ["GetCurrentProject"],
    "Project": [
        "GetCurrentTimeline",
        "GetMediaPool",
        "GetName",
        "GetTimelineByIndex",
        "GetTimelineCount",
        "GetTimelineFromUniqueId",
        "GetUniqueId",
        "SetCurrentTimeline",
    ],
    "MediaPool": ["DeleteTimelines"],
    "Timeline": [
        "DeleteClips",
        "DeleteMarkersByColor",
        "DuplicateTimeline",
        "GetItemListInTrack",
        "GetItemsByUniqueIds",
        "GetName",
        "GetSettings",
        "GetStartFrame",
        "GetTrackCount",
        "GetUniqueId",
        "MoveItems",
        "SetName",
        "SetTrackLock",
    ],
    "TimelineItem": [
        "ExportThumbnails",
        "GetCDL",
        "GetClipColor",
        "GetClipEnabled",
        "GetEnd",
        "GetFades",
        "GetFlagList",
        "GetFusionCompCount",
        "GetLinkedItems",
        "GetMarkers",
        "GetMediaPoolItem",
        "GetName",
        "GetNodeGraph",
        "GetProperties",
        "GetSourceAudioChannelMapping",
        "GetSourceEndFrame",
        "GetSourceStartFrame",
        "GetSpeed",
        "GetStart",
        "GetTrackTypeAndIndex",
        "GetType",
        "GetUniqueId",
    ],
    "MediaPoolItem": ["GetClipProperty"],
    "Graph": ["GetLUT", "GetNodeLabel", "GetNumNodes"],
}


class ResolveError(Exception):
    pass


class NotConnected(ResolveError):
    def __init__(self):
        super().__init__(
            "Can't reach DaVinci Resolve. Open your project, and check that Preferences > System > "
            "General > External scripting is set to Local."
        )


class ClosedDuringCreation(ResolveError):
    def __init__(self):
        super().__init__("Resolve closed before the clean timeline was finished. Your original timeline did not change.")


class NoSuchTimeline(ResolveError):
    pass


class FunctionMissing(ResolveError):
    def __init__(self, kind, names):
        super().__init__("This version of Resolve does not have: %s" % ", ".join("%s.%s" % (kind, name) for name in names))
        self.names = names


class HalfEdited(ResolveError):
    def __init__(self):
        super().__init__("The timeline is being edited in Resolve. Try again.")


def is_from_stopped_resolve(error):
    """Whether this is what a call on an old object raises after Resolve has quit. It also stays so after a restart."""
    return isinstance(error, TypeError) and "'NoneType' object is not callable" in str(error)


def missing_functions(kind, thing):
    """Names from REQUIRED_FUNCTIONS that this object does not have. hasattr says True for any name, so ask dir()."""
    return not_listed(kind, dir(thing))


def not_listed(kind, names):
    return sorted(set(REQUIRED_FUNCTIONS[kind]).difference(names))


class FunctionCheck:
    """Whether the running Resolve has every function in REQUIRED_FUNCTIONS. This is for the app only.

    dir() takes 3 to 11 milliseconds for each object, so each kind is looked at once for each running copy of Resolve. A kind
    that lacks a function is looked at again each time, so a wrong answer does not stay.
    """

    def __init__(self):
        self.process = None
        self.complete = set()  # The kinds that have every function.

    def use(self, process):
        """Call this before the others, with the ID of the running Resolve. For another one, everything is looked at again."""
        if process != self.process:
            self.process, self.complete = process, set()

    def require(self, kind, thing):
        """Raise FunctionMissing if this object lacks a function."""
        if kind in self.complete:
            return
        names = dir(thing)
        if not any(name[0].isupper() for name in names):
            return  # Not an object of a Resolve that answers, such as None. It says nothing about the version.
        missing = not_listed(kind, names)
        if missing:
            raise FunctionMissing(kind, missing)
        self.complete.add(kind)

    def require_on_timeline(self, timeline):
        """The same for the timeline and the first clip on its first video track that has media.

        Without such a clip, the kinds that need one wait for a later call.
        """
        if len(self.complete) == len(REQUIRED_FUNCTIONS):
            return
        self.require("Timeline", timeline)
        items = timeline.GetItemListInTrack("video", 1) if timeline.GetTrackCount("video") else None
        for item in items or []:
            try:
                self.require("TimelineItem", item)
            except FunctionMissing as error:
                if "GetType" not in error.names and item.GetType() != "video":
                    continue  # Only a clip says for sure what a clip has.
                raise
            media = item.GetType() == "video" and item.GetMediaPoolItem()
            if media:
                self.require("MediaPoolItem", media)
                self.require("Graph", item.GetNodeGraph())
                return


function_check = FunctionCheck()


def connect():
    """Resolve, or None if it accepts no connection. Ask again each time, because an object does not survive a restart."""
    import DaVinciResolveScript as dvr

    return dvr.scriptapp("Resolve")


def get_project():
    resolve = connect()
    project = resolve and resolve.GetProjectManager().GetCurrentProject()
    if not project:
        raise NotConnected()
    return project


def connection_state():
    """Whether Resolve can be reached and has a timeline open, for the check that the app makes every 2 seconds.

    It looks at the functions of each object before it calls one, because a call to a missing function raises the same error as
    a Resolve that has stopped.
    """
    try:
        resolve = connect()
        if not resolve:
            return {"state": "not connected"}
        function_check.require("Resolve", resolve)
        if not resolve.IsStudio():
            return {"state": "not studio"}
        manager = resolve.GetProjectManager()
        function_check.require("ProjectManager", manager)
        project = manager.GetCurrentProject()
        if not project:
            return {"state": "no timeline"}
        function_check.require("Project", project)
        function_check.require("MediaPool", project.GetMediaPool())
        timeline = project.GetCurrentTimeline()
        if timeline:
            function_check.require_on_timeline(timeline)
        return {"state": "ready" if timeline else "no timeline", "project": project.GetUniqueId()}
    except FunctionMissing:
        return {"state": "function missing"}
    except TypeError as error:
        if is_from_stopped_resolve(error):
            return {"state": "not connected"}
        raise


def get_timeline(project, timeline_id):
    timeline = project.GetTimelineFromUniqueId(timeline_id) if timeline_id else None
    if not timeline:
        raise NoSuchTimeline("That timeline is not in the project that is open in Resolve. Open its project again.")
    return timeline


def all_timelines(project):
    return [project.GetTimelineByIndex(i) for i in range(1, project.GetTimelineCount() + 1)]


def is_deleted(project_id, timeline_id):
    """Whether this project is open and really has no such timeline.

    One None from GetTimelineFromUniqueId is not enough, because every call on the object of a project gives None once another
    project is open.
    """
    project = get_project()
    if project.GetUniqueId() != project_id or project.GetTimelineCount() is None:
        return False
    listed = [t and t.GetUniqueId() for t in all_timelines(project)]
    if None in listed or timeline_id in listed:
        return False
    return get_project().GetUniqueId() == project_id


def judged_items(timeline):
    """Clips on the first video track, in order. Titles, generators and transitions are not judged."""
    if timeline.GetTrackCount("video") == 0:
        return []
    items = timeline.GetItemListInTrack("video", 1)
    if items is None:  # An empty track gives an empty list, so this timeline is gone.
        raise HalfEdited()
    kinds = [i.GetType() for i in items]
    if None in kinds:
        raise HalfEdited()
    return [i for i, kind in zip(items, kinds) if kind == "video" and i.GetMediaPoolItem()]


def linked_audio(item):
    return [x for x in item.GetLinkedItems() or [] if x.GetType() == "audio"]


def every_item(timeline):
    for kind in ("video", "audio", "subtitle"):
        for n in range(1, timeline.GetTrackCount(kind) + 1):
            for item in timeline.GetItemListInTrack(kind, n) or []:
                yield item


def ids(items):
    return {i.GetUniqueId() for i in items}


def with_audio(items):
    return [x for i in items for x in [i] + linked_audio(i)]


def timeline_base(timeline):
    """The start frame and the frame rate of the timeline, which clip_place and clip_info need."""
    return timeline.GetStartFrame(), float(timeline.GetSettings()["timelineFrameRate"])


def source_range(item):
    source = item.GetSourceStartFrame(), item.GetSourceEndFrame()
    if None in source:
        raise HalfEdited()
    return sorted(source)


def clip_place(item, base):
    """The ID, position, length, speed and source range of a clip, which an edit in Resolve can change.

    The base is the result of timeline_base.
    A clip keeps its ID when it is moved, trimmed or split, and an undo brings back its old ID. In the middle of an edit,
    Resolve answers None for a clip that it is changing or has just deleted.
    """
    first, fps = base
    clip_id, start, end = item.GetUniqueId(), item.GetStart(), item.GetEnd()
    if None in (clip_id, start, end):
        raise HalfEdited()
    return {
        "id": clip_id,
        "start": start - first,
        "seconds": (end - start) / fps,
        "speed": (item.GetSpeed() or {}).get("Percentage", 100.0),
        "source": source_range(item),
    }


def clip_info(item, base):
    media = item.GetMediaPoolItem()
    if not media:
        raise HalfEdited()
    props = media.GetClipProperty() or {}
    return {
        **clip_place(item, base),
        "name": item.GetName(),
        "path": props.get("File Path") or "",
        "fps": float(props.get("FPS") or base[1]),
    }


def other_items_count(everything, judged, each):
    """Items that a clean timeline leaves out, such as music, voice-over and titles.

    It takes the results of every_item and judged_items. The function "each" calls another one for every item of a list and
    returns the results.
    """
    left = set(each(everything, lambda i: i.GetUniqueId()))
    return len(left.difference(*each(judged, lambda i: ids(with_audio([i])))))


def frame_strip(item, count=6):
    length = int(item.GetEnd() - item.GetStart())
    frames = [{"frameOffset": length * (2 * n + 1) // (2 * count), "label": " "} for n in range(count)]
    sheet = item.ExportThumbnails(frames, {"maxDimension": 1440, "quality": 80})
    if not sheet.get("success"):
        raise ResolveError(sheet.get("error") or "Resolve could not render the frames.")
    meta = {k: sheet[k] for k in ("width", "height", "columns", "rows", "cellWidth", "cellHeight")}
    return base64.b64decode(sheet["data"]), meta


# --- Clean timeline -------------------------------------------------------


def fingerprint(item):
    """What must be identical on the original and the clean timeline, apart from the position on the timeline."""

    def common(x):
        return {
            "name": x.GetName(),
            "source": (x.GetSourceStartFrame(), x.GetSourceEndFrame()),
            "speed": (x.GetSpeed() or {}).get("Percentage"),
            "enabled": x.GetClipEnabled(),
            "fades": x.GetFades(),
            "properties": x.GetProperties(),
        }

    start, end = item.GetStart(), item.GetEnd()
    graph = item.GetNodeGraph()
    nodes = graph.GetNumNodes() if graph else 0
    result = common(item)
    result.update(
        length=end - start,
        color=item.GetClipColor(),
        flags=item.GetFlagList(),
        markers=item.GetMarkers(),
        fusion=item.GetFusionCompCount(),
        grade=[(graph.GetLUT(n), graph.GetNodeLabel(n), item.GetCDL(n)) for n in range(1, nodes + 1)],
        audio=[
            dict(
                common(a),
                track=a.GetTrackTypeAndIndex()[1],
                offset=(a.GetStart() - start, a.GetEnd() - end),
                channels=a.GetSourceAudioChannelMapping(),
            )
            for a in linked_audio(item)
        ],
    )
    return result


def open_timeline(project, timeline):
    if not project.SetCurrentTimeline(timeline):
        raise ResolveError("Resolve could not open the timeline '%s'." % timeline.GetName())


def fingerprints(project, timeline):
    """Clip id -> fingerprint, in order. Resolve reports all audio settings only for the timeline that is open."""
    open_timeline(project, timeline)
    return {i.GetUniqueId(): fingerprint(i) for i in judged_items(timeline)}


def find_gaps(timeline):
    """(gap start, gap end) wherever no item on any track plays, in order."""
    gaps, reached = [], timeline.GetStartFrame()
    for start, end in sorted((i.GetStart(), i.GetEnd()) for i in every_item(timeline)):
        if start > reached:
            gaps.append((reached, start))
        reached = max(reached, end)
    return gaps


def close_gaps(timeline):
    """Resolve's own DeleteGaps can report success and change nothing, so this moves the items."""
    for gap_start, gap_end in reversed(find_gaps(timeline)):
        after = [i for i in every_item(timeline) if i.GetStart() >= gap_end]
        timeline.MoveItems(after, {"startFrame": gap_start}, False)
    if find_gaps(timeline):
        raise ResolveError("Resolve could not close the gaps on the new timeline.")


def split_version(name):
    """'Cut v2' gives ('Cut', 2). A name without a version, such as 'Cut', gives ('Cut', 0)."""
    match = re.fullmatch(r"(.*?)\s+v(\d+)", name, re.IGNORECASE)
    return (match.group(1), int(match.group(2))) if match else (name, 0)


def newest_version(project, name):
    """(version, timeline) with the highest version of this name, or (0, None) if there are no numbered versions."""
    base = split_version(name)[0].lower()
    newest = (0, None)
    for timeline in all_timelines(project):
        other, version = split_version(timeline.GetName())
        if other.lower() == base and version > newest[0]:
            newest = (version, timeline)
    return newest


def newer_timeline(project, timeline):
    """The newest version of this timeline, or None if this one is the newest."""
    version, newest = newest_version(project, timeline.GetName())
    return newest if version > split_version(timeline.GetName())[1] else None


def next_version_name(project, name):
    """'Cut' and 'Cut v1' both give 'Cut v<highest existing version + 1>'."""
    return "%s v%d" % (split_version(name)[0], newest_version(project, name)[0] + 1)


def unfinished_name(project, name):
    """'Cut v2 (unfinished)', or 'Cut v2 (unfinished 2)' and so on if that is taken."""
    taken = {t.GetName() for t in all_timelines(project)}
    new, number = "%s (unfinished)" % name, 2
    while new in taken:
        new, number = "%s (unfinished %d)" % (name, number), number + 1
    return new


def has_unfinished_name(timeline):
    return bool(re.search(r" \(unfinished( \d+)?\)$", timeline.GetName()))


def find_by_name(project, name):
    """The timeline with this name, or None. Resolve never has two with the same name in a project."""
    # Both can be None in the middle of a change of the project.
    listed = [project.GetTimelineByIndex(i) for i in range(1, (project.GetTimelineCount() or 0) + 1)]
    return next((t for t in listed if t and t.GetName() == name), None)


def delete_unfinished(project, timeline, original_id):
    """Delete it. If it is open, open its original first, because Resolve would open any other timeline."""
    current = project.GetCurrentTimeline()
    if current and current.GetUniqueId() == timeline.GetUniqueId():
        original = project.GetTimelineFromUniqueId(original_id)
        if original:
            open_timeline(project, original)
    if not project.GetMediaPool().DeleteTimelines([timeline]):
        raise ResolveError("Resolve could not delete the unfinished timeline.")


def create_clean_timeline(project, original, rejected_ids, remember, forget):
    """Duplicate the original and delete the rejected clips and everything that is not judged.

    No clip is re-created this way, so grades, effects, speed and audio stay exact. The original is only read.
    Calls remember with the name of the new timeline before Resolve makes it, and with the name and its ID once it exists. Resolve
    finishes the duplicate even if Python stops meanwhile, and Python can then find it only by its name. Calls forget with both once the timeline
    is finished or deleted, or if there is none.
    Returns the ID and name of the new timeline, and a dict of original clip id -> new clip id.
    """
    user_timeline = project.GetCurrentTimeline()
    clean = clean_id = temporary_name = None
    try:
        before = fingerprints(project, original)
        kept = [clip_id for clip_id in before if clip_id not in rejected_ids]
        if len(kept) == len(before):
            raise ResolveError("No clip on this timeline is rejected, so there is nothing to leave out.")
        if not kept:
            raise ResolveError("Every clip is rejected, so the new timeline would be empty.")

        final_name = next_version_name(project, original.GetName())
        temporary_name = unfinished_name(project, final_name)
        remember(temporary_name)
        clean = original.DuplicateTimeline(temporary_name)
        if not clean:
            forget(temporary_name, None)
            raise ResolveError("Resolve could not duplicate the timeline.")
        clean_id = clean.GetUniqueId()
        remember(temporary_name, clean_id)
        # Resolve deletes only from the timeline that is open, and not from locked tracks.
        open_timeline(project, clean)
        for kind in ("video", "audio", "subtitle"):
            for n in range(1, clean.GetTrackCount(kind) + 1):
                clean.SetTrackLock(kind, n, False)

        copies = judged_items(clean)
        if len(copies) != len(before):
            raise ResolveError("The duplicated timeline does not match the original.")
        copy_ids = {old: copy.GetUniqueId() for old, copy in zip(before, copies)}
        keep_ids = ids(with_audio([c for old, c in zip(before, copies) if old not in rejected_ids]))
        reject_ids = ids(with_audio(copies)) - keep_ids
        everything = list(every_item(clean))
        rejected = [i for i in everything if i.GetUniqueId() in reject_ids]
        others = [i for i in everything if i.GetUniqueId() not in keep_ids | reject_ids]
        # Other tracks go first, because their items would block the gaps from closing.
        if others and not clean.DeleteClips(others, False):
            raise ResolveError("Resolve could not remove the other tracks from the new timeline.")
        if not clean.DeleteClips(rejected, True):
            raise ResolveError("Resolve could not remove the rejected clips from the new timeline.")
        close_gaps(clean)
        clean.DeleteMarkersByColor("All")

        after = fingerprints(project, clean)
        if list(after) != [copy_ids[old] for old in kept] or list(after.values()) != [before[old] for old in kept]:
            raise ResolveError("The new timeline did not match your clips, so it was deleted.")
        if not clean.SetName(final_name):
            raise ResolveError("Resolve could not name the new timeline '%s', so it was deleted." % final_name)
    except Exception as error:
        try:
            project.SetCurrentTimeline(user_timeline)
            deleted = clean and project.GetMediaPool().DeleteTimelines([clean])
        except TypeError as failure:
            if is_from_stopped_resolve(failure):
                raise ClosedDuringCreation() from error
            raise
        if deleted:
            forget(temporary_name, clean_id)
        elif clean:
            raise ResolveError("The clean timeline was not finished, and Resolve could not delete it.") from error
        raise
    # Outside of the try, because an error here must not delete a finished timeline.
    forget(temporary_name, clean_id)
    return clean_id, final_name, {old: copy_ids[old] for old in kept}
