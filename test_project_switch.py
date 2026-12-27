#!/usr/bin/env python3
"""Check when test_resolve.py may switch projects and that it finds the way back. Resolve is not needed.

Run: python3 test_project_switch.py
"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import resolve_ops
import test_resolve
from test_resolve import PREFIX, TEST_PROJECT, Previous, Stop, clean_up, folder_path, open_test_project, reason_to_stay


class Timeline:
    def __init__(self, name):
        self.name = name

    def GetName(self):
        return self.name

    def GetUniqueId(self):
        return "id of " + self.name


class Folder:
    """The top folder of a media pool."""

    def __init__(self, clips=(), folders=()):
        self.clips, self.folders = list(clips), list(folders)

    def GetClipList(self):
        return self.clips

    def GetSubFolderList(self):
        return self.folders


class Project:
    def __init__(self, name, timelines=(), clips=(), bins=(), rendering=False, mode="single_user"):
        self.name, self.rendering, self.mode = name, rendering, mode
        self.timelines = [Timeline(t) for t in timelines]
        self.current = self.timelines[0] if self.timelines else None
        self.root = Folder(clips, bins)

    def GetName(self):
        return self.name

    def GetUniqueId(self):
        return id(self)

    def IsRenderingInProgress(self):
        return self.rendering

    def GetTimelineCount(self):
        return len(self.timelines)

    def GetCurrentTimeline(self):
        return self.current

    def SetCurrentTimeline(self, timeline):
        self.current = timeline
        return True

    def GetTimelineFromUniqueId(self, timeline_id):
        return next((t for t in self.timelines if t.GetUniqueId() == timeline_id), None)

    def GetMediaPool(self):
        return self

    def GetRootFolder(self):
        return self.root

    def SetSettings(self, settings):
        return True


class Manager:
    """A Project Manager as Resolve 21.2.2 behaves. See docs/agents/resolve-scripting.md.

    saved has the saved projects by folder path. () is the top folder.
    """

    def __init__(self, project, saved, folder=()):
        self.project, self.saved, self.folder = project, saved, folder
        self.loaded = []

    def GetCurrentProject(self):
        return self.project

    def GetCurrentFolder(self):
        return self.folder[-1] if self.folder else ""

    def GotoRootFolder(self):
        self.folder = ()
        return True

    def GotoParentFolder(self):
        self.folder = self.folder[:-1]
        return True

    def OpenFolder(self, name):
        if self.folder + (name,) not in self.saved:
            return False
        self.folder += (name,)
        return True

    def GetFolderListInCurrentFolder(self):
        return [path[-1] for path in self.saved if path and path[:-1] == self.folder]

    def GetProjectListInCurrentFolder(self):
        return [p.name for p in self.saved[self.folder]]

    def GetProjectAttributesInCurrentFolder(self):
        return {p.name: {"liveCollaborationMode": p.mode} for p in self.saved[self.folder]}

    def LoadProject(self, name):
        found = next((p for p in self.saved[self.folder] if p.name == name), None)
        if found:
            self.project = found
            self.loaded.append(name)
        return found

    def CreateProject(self, name):
        self.project = Project(name)
        return self.project


class StoppedManager:
    """A Project Manager object from a Resolve that has quit since."""

    def GetCurrentProject(self):
        raise TypeError("'NoneType' object is not callable")


class Bench:
    """Stands for the Bench of the script and records which project it empties."""

    def __init__(self, resolve, manager):
        self.resolve, self.manager = resolve, manager
        self.project = manager.GetCurrentProject()
        self.emptied = []

    def empty(self):
        self.emptied.append(self.manager.GetCurrentProject().GetName())


class Resolve:
    def __init__(self):
        self.page = "edit"

    def GetCurrentPage(self):
        return self.page

    def OpenPage(self, page):
        self.page = page
        return True


class SwitchTest(unittest.TestCase):
    def setUp(self):
        self.set_live_save("true")

    def set_live_save(self, value):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        preferences = Path(folder.name) / "config.user.xml"
        if value:
            preferences.write_text("<IsProjectLiveSaveEnabled>%s</IsProjectLiveSaveEnabled>" % value)
        patch = mock.patch.object(test_resolve, "PREFERENCES", preferences)
        patch.start()
        self.addCleanup(patch.stop)


class ReasonToStayTest(SwitchTest):
    def reason(self, project, saved):
        return reason_to_stay(Manager(project, saved), project)

    def test_a_saved_project_is_safe_to_leave(self):
        film = Project("Film", timelines=["Cut"])
        self.assertIsNone(self.reason(film, {(): [film]}))

    def test_an_empty_project_that_was_never_saved_is_safe_to_leave(self):
        self.assertIsNone(self.reason(Project("Untitled Project"), {(): []}))

    def test_a_render_is_running(self):
        film = Project("Film", rendering=True)
        self.assertEqual(self.reason(film, {(): [film]}), "It is rendering.")

    def test_a_render_is_running_in_an_empty_project(self):
        self.assertEqual(self.reason(Project("Untitled Project", rendering=True), {(): []}), "It is rendering.")

    def test_other_people_can_work_in_it(self):
        film = Project("Film", mode="multi_user")
        self.assertEqual(self.reason(film, {(): [film]}), "Other people can work in it.")

    def test_live_save_is_off_or_unknown(self):
        film = Project("Film")
        for value in ("false", None):
            with self.subTest(value=value):
                self.set_live_save(value)
                self.assertIn("Live Save is off", self.reason(film, {(): [film]}))

    def test_content_that_was_never_saved(self):
        for content in (dict(timelines=["Cut"]), dict(clips=["A.mov"]), dict(bins=["Day 1"])):
            with self.subTest(content=content):
                self.assertIn("never saved", self.reason(Project("Untitled Project", **content), {(): []}))

    def test_an_empty_project_that_is_saved_in_another_folder(self):
        film = Project("Film")
        saved = {(): [], ("Clients",): [], ("Clients", "Anna"): [film]}
        self.assertIn("another folder", self.reason(film, saved))

    def test_the_shown_folder_stays_the_same(self):
        manager = Manager(Project("Untitled Project"), {(): [], ("Clients",): [], ("Private",): []}, ("Clients",))
        reason_to_stay(manager, manager.project)
        self.assertEqual(manager.folder, ("Clients",))


class FilmOptionTest(unittest.TestCase):
    """Wrong options stop the script before it connects to Resolve."""

    def run_script(self, *arguments):
        errors = io.StringIO()
        with mock.patch.object(test_resolve, "connect", side_effect=AssertionError("It connected")), \
                mock.patch("sys.argv", ["test_resolve.py", *arguments]), contextlib.redirect_stderr(errors):
            with self.assertRaises(SystemExit) as stop:
                test_resolve.main()
        return str(stop.exception.code) + errors.getvalue()

    def test_a_film_that_does_not_exist_is_named(self):
        self.assertIn("There is no file at /nowhere/film.mov", self.run_script("--hold", "--film", __file__, "--film", "/nowhere/film.mov"))

    def test_a_film_needs_hold_and_no_clips(self):
        self.assertIn("only with --hold", self.run_script("--film", __file__))
        self.assertIn("only with --hold", self.run_script("--hold", "--clips", "5", "--film", __file__))


class SwitchAndReturnTest(SwitchTest):
    def go(self, manager):
        """Remember the open project and open the test project, as the script does."""
        self.resolve = Resolve()
        previous = Previous(self.resolve, manager, manager.project)
        open_test_project(manager)
        self.assertEqual(manager.project.name, TEST_PROJECT)
        return previous

    def test_an_unsafe_project_stays_open(self):
        film = Project("Film", rendering=True)
        manager = Manager(film, {(): [film, Project(TEST_PROJECT)]})
        with self.assertRaisesRegex(Stop, "Nothing was changed"):
            open_test_project(manager)
        self.assertIs(manager.project, film)
        self.assertEqual(manager.loaded, [])

    def test_a_test_project_with_other_things_in_it_is_refused(self):
        film = Project("Film")
        manager = Manager(film, {(): [film, Project(TEST_PROJECT, clips=[Timeline("Holiday.mov")])]})
        with self.assertRaisesRegex(Stop, "Holiday.mov"):
            open_test_project(manager)

    def test_a_test_project_that_an_earlier_run_left_is_opened(self):
        # The films in the folder have their own names.
        left = Project(TEST_PROJECT, timelines=["Cut"], clips=[Timeline(PREFIX + " film.mov")], bins=[Folder([Timeline("Holiday.mov")])])
        left.root.folders[0].GetName = lambda: PREFIX + " films"
        manager = Manager(Project("Film"), {(): [left]})
        manager.saved[()].append(manager.project)
        self.go(manager)

    def test_a_project_in_a_nested_folder_opens_again(self):
        # Another project at the top has the same name.
        film = Project("Film", timelines=["Cut", "Cut v1"])
        saved = {(): [Project("Film")], ("Clients",): [], ("Clients", "Anna"): [film]}
        manager = Manager(film, saved, ("Clients", "Anna"))
        previous = self.go(manager)
        film.current = film.timelines[1]
        self.resolve.page = "color"
        previous.go_back()
        self.assertIs(manager.project, film)
        self.assertEqual(film.current.name, "Cut")
        self.assertEqual(folder_path(manager), ["Clients", "Anna"])
        self.assertEqual(self.resolve.page, "edit")

    def test_a_project_opened_during_the_run_stays_open(self):
        film, other = Project("Film"), Project("Other")
        manager = Manager(film, {(): [film, other]})
        previous = self.go(manager)
        manager.project, manager.loaded = other, []
        with self.assertRaisesRegex(Stop, "'Other' was opened meanwhile"):
            previous.go_back()
        self.assertIs(manager.project, other)
        self.assertEqual(manager.loaded, [])

    def test_the_wrong_project_with_the_same_name_is_reported(self):
        film = Project("Film")
        manager = Manager(film, {(): [film]})
        previous = self.go(manager)
        manager.saved[()] = [Project("Film")]
        with self.assertRaisesRegex(Stop, "Could not open your project 'Film' again"):
            previous.go_back()

    def test_an_empty_project_that_was_never_saved_is_made_again(self):
        manager = Manager(Project("Untitled Project"), {(): []})
        self.go(manager).go_back()
        self.assertEqual(manager.project.name, "Untitled Project")


class RestartTest(SwitchTest):
    """Resolve was restarted while the script waited, so the script has to connect again to clean up."""

    def setUp(self):
        super().setUp()
        self.film = Project("Film", timelines=["Cut", "Cut v1"])
        self.other = Project("Other", timelines=["Teaser"])
        self.test_project = Project(TEST_PROJECT)
        self.saved = {(): [self.test_project, self.other], ("Clients",): [self.film]}

    def start(self):
        """The script with the test project open, started while 'Film' was open."""
        manager = Manager(self.film, self.saved, ("Clients",))
        self.before = Previous(Resolve(), manager, self.film)
        self.bench = Bench(self.before.resolve, manager)
        open_test_project(manager)

    def restart(self, project):
        """Resolve runs again and has this project open."""
        self.bench.manager = self.before.manager = StoppedManager()
        self.manager = Manager(project, self.saved)
        connect = mock.patch.object(test_resolve, "connect", lambda: (Resolve(), self.manager))
        connect.start()
        self.addCleanup(connect.stop)

    def test_without_a_restart_it_does_not_connect_again(self):
        self.start()
        with mock.patch.object(test_resolve, "connect", side_effect=AssertionError):
            clean_up(self.bench, self.before)
        self.assertEqual(self.bench.emptied, [TEST_PROJECT])
        self.assertIs(self.bench.manager.project, self.film)

    def test_it_goes_back_from_the_new_project_that_resolve_opens(self):
        self.start()
        self.restart(Project("Untitled Project"))
        clean_up(self.bench, self.before)
        self.assertEqual(self.bench.emptied, [TEST_PROJECT])
        self.assertIs(self.manager.project, self.film)
        self.assertEqual(self.film.current.name, "Cut")
        self.assertEqual(folder_path(self.manager), ["Clients"])

    def test_it_goes_back_if_the_test_project_was_opened_by_hand(self):
        self.start()
        self.restart(self.test_project)
        clean_up(self.bench, self.before)
        self.assertEqual(self.bench.emptied, [TEST_PROJECT])
        self.assertIs(self.manager.project, self.film)

    def test_a_project_opened_after_the_restart_is_open_again_at_the_end(self):
        self.start()
        self.restart(self.other)
        clean_up(self.bench, self.before)
        self.assertEqual(self.bench.emptied, [TEST_PROJECT])
        self.assertIs(self.manager.project, self.other)

    def test_an_unsafe_project_stays_open_after_the_restart(self):
        unsaved = Project("Untitled Project", timelines=["Cut"])
        for project, live_save in ((unsaved, "true"), (self.other, "false")):
            with self.subTest(project=project.name):
                self.start()
                self.restart(project)
                self.set_live_save(live_save)
                with self.assertRaisesRegex(Stop, "does not switch away"):
                    clean_up(self.bench, self.before)
                self.assertIs(self.manager.project, project)
                self.assertEqual(self.manager.loaded, [])
                self.assertEqual(self.bench.emptied, [])
                self.set_live_save("true")

    def test_it_goes_back_if_the_test_project_holds_other_things_after_the_restart(self):
        self.start()
        self.restart(Project("Untitled Project"))
        self.test_project.root.clips.append(Timeline("Holiday.mov"))
        with self.assertRaisesRegex(Stop, "Holiday.mov"):
            clean_up(self.bench, self.before)
        self.assertEqual(self.bench.emptied, [])
        self.assertIs(self.manager.project, self.film)

    def test_resolve_is_still_closed(self):
        self.start()
        self.bench.manager = self.before.manager = StoppedManager()
        with mock.patch.object(test_resolve, "connect", side_effect=resolve_ops.ResolveError("closed")):
            with self.assertRaisesRegex(Stop, "still in the project"):
                clean_up(self.bench, self.before)
        self.assertEqual(self.bench.emptied, [])


if __name__ == "__main__":
    unittest.main()
