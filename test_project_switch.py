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
from test_resolve import (
    OTHER_PROJECT, PREFIX, TEST_PROJECT, Previous, Stop, clean_up, folder_path, make_other_project, open_test_project, reason_to_stay,
    remove_other_project, reopen, try_file,
)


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
        self.in_memory = []
        self.deleted = []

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
            self.in_memory.append(self.project)
            self.project = found
            self.loaded.append(name)
        return found

    def CreateProject(self, name):
        if name in self.GetProjectListInCurrentFolder():
            return None
        self.in_memory.append(self.project)
        self.project = Project(name)
        if name in (TEST_PROJECT, OTHER_PROJECT):
            self.saved[self.folder].append(self.project)
        return self.project

    def CloseProject(self, project):
        self.in_memory = [p for p in self.in_memory if p is not project]
        return True

    def DeleteProject(self, name):
        found = next(p for p in self.saved[self.folder] if p.name == name)
        if found is self.project or any(p is found for p in self.in_memory):
            return False
        self.saved[self.folder].remove(found)
        self.deleted.append(found)
        return True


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

    def import_media(self):
        pass

    say = staticmethod(test_resolve.Bench.say)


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
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.saved_id = Path(folder.name) / "build" / "other test project.json"
        self.replace("OTHER_PROJECT_ID", self.saved_id)
        data = mock.patch.object(test_resolve.select_tool, "DATA", Path(folder.name))  # Never the real decisions.
        data.start()
        self.addCleanup(data.stop)

    def set_live_save(self, value):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        preferences = Path(folder.name) / "config.user.xml"
        if value:
            preferences.write_text("<IsProjectLiveSaveEnabled>%s</IsProjectLiveSaveEnabled>" % value)
        self.replace("PREFERENCES", preferences)

    def replace(self, name, value):
        patch = mock.patch.object(test_resolve, name, value)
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


class OptionTest(unittest.TestCase):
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

    def test_the_other_project_needs_hold_and_no_clips_or_films(self):
        for options in (["--other-project"], ["--hold", "--other-project", "--clips", "5"], ["--hold", "--other-project", "0"]):
            self.assertIn("only with --hold", self.run_script(*options), options)

    def test_reopen_works_only_alone(self):
        self.assertIn("only alone", self.run_script("--reopen", "--hold"))

    def test_try_works_only_alone(self):
        for options in (["--try", __file__, "--hold"], ["--hold", "--try", __file__], ["--try=" + __file__, "--clips", "5"]):
            self.assertIn("only alone", self.run_script(*options), options)

    def test_a_file_that_cannot_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            wrong = Path(folder) / "wrong.py"
            wrong.write_text("def (")
            for path in (wrong, Path(folder) / "missing.py"):
                self.assertIn("Nothing was changed", self.run_script("--try", str(path)))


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


class MessageTest(SwitchTest):
    """What the script says about the project that is open at the end."""

    STAYS = "The test project was already open, so it stays open afterwards.\n"
    LEFT = "An earlier run left '%s' open, so the test project stays open afterwards.\n" % OTHER_PROJECT

    def run_script(self, project, *arguments, saved=True):
        """The output of the whole script with stand-ins, and the project that is open afterwards."""
        projects = [Project(TEST_PROJECT)] if project.name != TEST_PROJECT else []
        self.manager = Manager(project, {(): projects + [project] * saved})
        resolve, output = Resolve(), io.StringIO()
        resolve.GetVersionString = lambda: "21.2.2"
        self.replace("connect", lambda: (resolve, self.manager))
        self.replace("Bench", lambda resolve, manager, project, folder: Bench(resolve, manager))
        self.replace("hold", lambda *rest: None)
        self.replace("run_checks", lambda *rest: 0)
        with mock.patch.object(test_resolve.signal, "signal"), mock.patch("sys.argv", ["test_resolve.py", *arguments]), \
                contextlib.redirect_stdout(output), contextlib.suppress(SystemExit):
            test_resolve.main()
        return output.getvalue(), self.manager.project.name

    def test_it_says_that_the_test_project_stays_open_only_if_it_was_open(self):
        with tempfile.NamedTemporaryFile(suffix=".py") as file:
            for options in ([], ["--only", "Reads"], ["--clips", "5"], ["--hold"], ["--hold", "--other-project"], ["--try", file.name]):
                with self.subTest(options):
                    output, name = self.run_script(Project(TEST_PROJECT), *options)
                    self.assertEqual((output.count(self.STAYS), name), (1, TEST_PROJECT))
                    output, name = self.run_script(Project("Film"), *options)
                    self.assertNotIn("stays open", output)
                    self.assertEqual(name, "Film")

    def test_it_says_that_the_test_project_stays_open_after_a_run_that_was_cut_off(self):
        left = Project(OTHER_PROJECT)
        self.saved_id.parent.mkdir()
        self.saved_id.write_text(str(left.GetUniqueId()))
        output, name = self.run_script(left, "--hold")
        self.assertIn(self.LEFT, output)
        self.assertNotIn(self.STAYS, output)
        self.assertEqual(name, TEST_PROJECT)

    def test_after_hold_it_says_which_project_is_open(self):
        for project, saved, last in (
            (Project("Film"), True, "The project 'Film' is open again."),
            (Project(TEST_PROJECT), True, "The test project is still open."),
            (Project("Untitled Project"), False, "The project 'Untitled Project' was empty and never saved, so a new empty one with that name is open."),
        ):
            with self.subTest(project.name):
                output, name = self.run_script(project, "--hold", saved=saved)
                self.assertEqual(name, project.name)
                self.assertEqual(output.splitlines()[-1], last)


class OtherProjectTest(SwitchTest):
    def setUp(self):
        super().setUp()
        self.film = Project("Film")
        self.test_project = Project(TEST_PROJECT)
        self.manager = Manager(self.test_project, {(): [self.film, self.test_project], ("Clients",): []})

    def names(self):
        return [p.name for p in self.manager.saved[()]]

    def test_it_is_made_and_deleted_and_the_test_project_is_open_again(self):
        other = make_other_project(self.manager)
        self.assertIs(self.manager.project, other)
        other.timelines.append(Timeline(PREFIX + " other"))
        remove_other_project(self.manager)
        self.assertIs(self.manager.project, self.test_project)
        self.assertEqual(self.names(), ["Film", TEST_PROJECT])
        self.assertFalse(self.saved_id.exists())

    def test_one_that_a_cut_off_run_left_is_deleted_by_the_next_run(self):
        for open_project in (self.test_project, None):
            with self.subTest(open_project=open_project and open_project.name):
                self.manager.project = self.test_project
                other = make_other_project(self.manager)
                # Resolve may still have it open. Then the next run opens the test project first.
                self.manager.project = open_project or other
                open_test_project(self.manager)
                remove_other_project(self.manager)
                self.assertIs(self.manager.project, self.test_project)
                self.assertEqual(self.names(), ["Film", TEST_PROJECT])

    def test_a_project_with_that_name_from_someone_else_is_never_opened_or_deleted(self):
        theirs = Project(OTHER_PROJECT)
        self.manager.saved[()].append(theirs)
        remove_other_project(self.manager)
        with self.assertRaisesRegex(Stop, "did not make"):
            make_other_project(self.manager)
        remove_other_project(self.manager)
        self.assertEqual((self.manager.loaded, self.manager.deleted), ([], []))

    def test_a_project_that_took_the_name_later_is_not_deleted(self):
        other = make_other_project(self.manager)
        self.manager.saved[()].remove(other)
        self.manager.saved[()].append(Project(OTHER_PROJECT))
        self.manager.project = self.test_project
        remove_other_project(self.manager)
        self.assertEqual(self.manager.deleted, [])
        self.assertIs(self.manager.project, self.test_project)

    def test_one_that_was_renamed_is_not_deleted(self):
        other = make_other_project(self.manager)
        other.name = "Keep this"
        with self.assertRaisesRegex(Stop, "'Keep this' was opened meanwhile"):
            remove_other_project(self.manager)
        self.assertEqual(self.manager.deleted, [])

    def test_one_that_holds_other_things_stays(self):
        make_other_project(self.manager).root.clips.append(Timeline("Holiday.mov"))
        with self.assertRaisesRegex(Stop, "Holiday.mov"):
            remove_other_project(self.manager)
        self.assertEqual(self.manager.deleted, [])
        self.assertIs(self.manager.project, self.test_project)
        remove_other_project(self.manager)  # The next run leaves it alone.
        self.assertEqual(self.manager.deleted, [])

    def test_the_switch_to_it_is_as_careful_as_any_other(self):
        self.set_live_save("false")
        with self.assertRaisesRegex(Stop, "Live Save is off"):
            make_other_project(self.manager)
        self.set_live_save("true")
        self.manager.project = self.film
        with self.assertRaisesRegex(Stop, "no longer open"):
            make_other_project(self.manager)
        self.assertEqual(self.names(), ["Film", TEST_PROJECT])

    def test_a_project_opened_by_hand_meanwhile_stays_open(self):
        make_other_project(self.manager)
        self.manager.project = self.film
        with self.assertRaisesRegex(Stop, "'Film' was opened meanwhile"):
            remove_other_project(self.manager)
        self.assertIs(self.manager.project, self.film)

    def test_the_end_of_the_script_deletes_it_wherever_the_script_stopped(self):
        self.manager.project = self.film
        before = Previous(Resolve(), self.manager, self.film)
        open_test_project(self.manager)
        bench = Bench(before.resolve, self.manager)
        make_other_project(self.manager)
        clean_up(bench, before)
        self.assertEqual(bench.emptied, [TEST_PROJECT])
        self.assertEqual(self.names(), ["Film", TEST_PROJECT])
        self.assertIs(self.manager.project, self.film)


class ReopenTest(SwitchTest):
    def test_it_opens_the_test_project_after_a_restart(self):
        left = Project(TEST_PROJECT, timelines=["Cut"])
        manager = Manager(Project("Untitled Project"), {(): [left], ("Clients",): []}, ("Clients",))
        self.assertIs(reopen(manager), left)
        self.assertIs(manager.project, left)

    def test_it_makes_no_project_and_leaves_no_unsafe_one(self):
        untitled = Project("Untitled Project")
        manager = Manager(untitled, {(): []})
        with self.assertRaisesRegex(Stop, "no test project"):
            reopen(manager)
        manager = Manager(Project("Untitled Project", timelines=["Cut"]), {(): [Project(TEST_PROJECT)]})
        with self.assertRaisesRegex(Stop, "never saved"):
            reopen(manager)
        self.assertEqual(manager.loaded, [])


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

    def test_the_other_project_is_deleted_after_the_restart_too(self):
        self.start()
        other = make_other_project(self.bench.manager)
        for project in (Project("Untitled Project"), other):
            with self.subTest(open_after_the_restart=project.name):
                self.restart(project)
                if other not in self.saved[()]:
                    other = make_other_project(Manager(self.test_project, self.saved))
                    self.manager.project = other
                clean_up(self.bench, self.before)
                self.assertNotIn(OTHER_PROJECT, [p.name for p in self.saved[()]])
                self.assertIs(self.manager.project, self.film)

    def test_a_project_opened_after_the_restart_is_open_again_at_the_end(self):
        self.start()
        self.restart(self.other)
        self.assertEqual(clean_up(self.bench, self.before), "The project 'Other' is open again.")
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

    def try_code(self, source):
        """Whether the file failed, and what the script printed. The script has cleaned up afterwards, as main does."""
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            try:
                failed = try_file(self.bench, Path("lab.py"), compile(source, "lab.py", "exec"))
            finally:
                clean_up(self.bench, self.before)
        return failed, output.getvalue()

    def test_a_tried_file_finds_the_bench_and_the_project_comes_back(self):
        self.start()
        failed, output = self.try_code("print(bench.manager.GetCurrentProject().GetName(), ops.split_version('Cut v2'), select_tool.list_id([]) != '')")
        self.assertEqual((failed, output), (False, TEST_PROJECT + " ('Cut', 2) True\n"))
        self.assertEqual(self.bench.emptied, [TEST_PROJECT, TEST_PROJECT])
        self.assertIs(self.bench.manager.project, self.film)

    def test_a_tried_file_that_fails_is_cleaned_up_too(self):
        for source, message in (("1 / 0", "ZeroDivisionError"), ("raise SystemExit('enough')", "enough")):
            with self.subTest(source):
                self.start()
                failed, output = self.try_code(source)
                self.assertTrue(failed)
                self.assertIn(message, output)
                self.assertNotIn("stopped answering", output)
                self.assertEqual(self.bench.emptied, [TEST_PROJECT, TEST_PROJECT])
                self.assertIs(self.bench.manager.project, self.film)

    def test_a_tried_file_that_ends_resolve_is_reported_and_cleaned_up_after_a_restart(self):
        for what, manager in (("closed", StoppedManager()), ("answers None", Manager(None, self.saved))):
            with self.subTest(what):
                self.start()
                self.restart(Project("Untitled Project"))
                self.bench.manager = Manager(self.test_project, self.saved)
                self.bench.gone = manager
                failed, output = self.try_code("bench.manager = bench.gone")
                self.assertTrue(failed)
                self.assertIn("Resolve stopped answering while lab.py ran", output)
                self.assertEqual(self.bench.emptied, [TEST_PROJECT, TEST_PROJECT])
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
