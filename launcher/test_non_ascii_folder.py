"""#1040: on Windows a data folder whose path the build tools cannot read is refused before any download:
python3 -m unittest launcher/test_non_ascii_folder.py

The rule runs everywhere with Windows played (IS_WINDOWS and the code page given); the end-to-end cases (the
real registry, a junction, the launcher through a pipe) run on the Windows CI job."""
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from forza_launcher import builder, cli, datafolder, paths, prepare  # noqa: E402

NANDU = "p-ñandú été"
CYRILLIC = "Привет"


def windows(code_page=1252):
    """Windows played on any system: the rule's switch and the registry's code page."""
    return [mock.patch.object(datafolder, "IS_WINDOWS", True),
            mock.patch.object(datafolder, "system_code_page", return_value=code_page)]


class Rule(unittest.TestCase):
    def test_each_character_once_in_order(self):
        self.assertEqual(datafolder.non_ascii_chars("C:\\Games\\" + NANDU + "\\datos"), "ñ ú é")
        self.assertEqual(datafolder.non_ascii_chars("C:\\Users\\" + CYRILLIC), "П р и в е т")
        self.assertEqual(datafolder.non_ascii_chars("C:\\Games\\Ann’s – €5 folder"), "’ – €")   # not only letters
        self.assertEqual(datafolder.non_ascii_chars("C:\\Games\\Forza Horizon (1) [x] ;%"), "")

    def test_only_windows_and_only_without_a_utf8_code_page(self):
        p = "C:\\Games\\" + NANDU
        self.assertEqual(datafolder.unbuildable_chars(p, windows=False, code_page=1252), "")   # Linux, macOS
        self.assertEqual(datafolder.unbuildable_chars(p, windows=True, code_page=1252), "ñ ú é")
        self.assertEqual(datafolder.unbuildable_chars(p, windows=True, code_page=65001), "")  # Beta UTF-8 on
        with mock.patch.object(datafolder, "system_code_page", return_value=None):          # unreadable: refuse
            self.assertEqual(datafolder.unbuildable_chars(p, windows=True), "ñ ú é")
        with mock.patch.object(datafolder, "system_code_page") as read:                    # plain: nothing read
            self.assertEqual(datafolder.unbuildable_chars("C:\\Games\\Forza", windows=True), "")
        read.assert_not_called()

    def test_the_code_page_is_read_from_the_registry_value(self):
        self.assertEqual(datafolder.system_code_page(read=lambda: "1252"), 1252)
        self.assertEqual(datafolder.system_code_page(read=lambda: "65001"), 65001)
        self.assertIsNone(datafolder.system_code_page(read=lambda: "x"))

        def denied():
            raise PermissionError(5, "Access is denied")
        self.assertIsNone(datafolder.system_code_page(read=denied))
        self.assertEqual(datafolder.CODEPAGE_KEY, r"SYSTEM\CurrentControlSet\Control\Nls\CodePage")

    @unittest.skipIf(sys.platform == "win32", "symbolic links need a privilege on Windows (the junction case is below)")
    def test_a_plain_link_to_such_a_folder_is_refused_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / NANDU
            real.mkdir()
            os.symlink(real, Path(tmp) / "plain")
            self.assertEqual(datafolder.unbuildable_chars(Path(tmp) / "plain", windows=True, code_page=1252),
                             "ñ ú é")

    def test_the_suggestion_is_never_such_a_folder(self):
        local = "C:\\Users\\José\\AppData\\Local\\ForzaReImagined"
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "suggested_folder", return_value=Path(local)), \
                mock.patch.dict(os.environ, {"SystemDrive": "C:"}):
            self.assertEqual(datafolder._other_than("D:\\Spiele\\" + NANDU), "C:\\ForzaReImagined")
            with mock.patch.dict(os.environ, {"SystemDrive": "E:"}):
                self.assertEqual(datafolder._other_than("D:\\x"), "E:\\ForzaReImagined")
            with mock.patch.dict(os.environ, {"SystemDrive": "Ж:"}):           # never a strange drive name
                self.assertEqual(datafolder._other_than("D:\\x"), "C:\\ForzaReImagined")
            for suggestion in (datafolder._other_than("D:\\" + CYRILLIC), datafolder._other_than(local)):
                self.assertEqual(datafolder.non_ascii_chars(suggestion), "")

    def test_a_plain_account_keeps_its_suggestion(self):
        """Unchanged: the usual folder is suggested, and C:\\ForzaReImagined when the path is that folder."""
        local = Path("C:\\Users\\ann\\AppData\\Local\\ForzaReImagined")
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "suggested_folder", return_value=local), \
                mock.patch.dict(os.environ, {"SystemDrive": "C:"}):
            self.assertEqual(datafolder._other_than("D:\\Games"), str(local))
            self.assertEqual(datafolder._other_than(local), "C:\\ForzaReImagined")


class WhereItIsSaid(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        paths.reset_portable()
        self.addCleanup(paths.reset_portable)

    def test_check_folder_refuses_before_writing_anything(self):
        p = self.t / NANDU / "data"
        patches = windows() + [mock.patch.object(datafolder, "probe_writable"),
                               mock.patch.object(datafolder, "suggested_folder",
                                                 return_value=Path("C:\\Users\\José\\AppData\\Local\\ForzaReImagined"))]
        for x in patches:
            x.start()
            self.addCleanup(x.stop)
        out = datafolder.check_folder(p)
        datafolder.probe_writable.assert_not_called()
        self.assertEqual(len(out), 1)
        level, text = out[0]
        self.assertEqual(level, "error")
        self.assertTrue(text.startswith(f"The game cannot be built in {p}: its path has characters that the build "
                                        "tools cannot read on this PC: ñ ú é. "), text)
        self.assertEqual(text.count("ñ"), 2)            # once in the path, once in the list
        self.assertIn(datafolder.CHANGE_FOLDER_UI, text)
        self.assertIn("for example C:\\ForzaReImagined", text)
        self.assertNotIn("A to Z", text)
        self.assertFalse(p.exists())

    def test_with_a_data_folder_of_its_own_it_says_how_to_use_another(self):
        p = self.t / NANDU / "recompdata"
        with mock.patch.dict(os.environ, {paths.DATA_ENV: str(p)}), \
                mock.patch.object(datafolder.paths, "portable_source", return_value=paths.SOURCE_ENV):
            paths.reset_portable()
            text = datafolder.unbuildable_message(p, "ñ ú é")
        self.assertIn(datafolder.own_folder_fix(plain=True), text)
        self.assertNotIn(datafolder.CHANGE_FOLDER_UI, text)

    def test_build_stops_before_the_lock_and_any_download(self):
        p = self.t / NANDU
        for x in windows():
            x.start()
            self.addCleanup(x.stop)
        with mock.patch.object(builder, "build_lock") as lock, mock.patch.object(builder, "_run_build") as inner:
            with self.assertRaises(builder.FolderBlocked) as cm:
                builder.run_build(builder.Options(p, 1), builder.Reporter(), p / "game")
        lock.assert_not_called()
        inner.assert_not_called()
        self.assertTrue(str(cm.exception).startswith(datafolder.UNBUILDABLE_START))
        self.assertFalse(p.exists())

    def plain_folder_checks(self):
        return [mock.patch.object(datafolder, "probe_writable", return_value=None),
                mock.patch.object(datafolder, "in_onedrive", return_value=None),
                mock.patch.object(builder.build_env, "free_disk", return_value=100 * 2 ** 30)]

    def test_game_files_kept_in_such_a_folder_stop_a_base_game_build(self):
        p, game = self.t / "data", self.t / CYRILLIC / "game"
        for x in windows() + self.plain_folder_checks():
            x.start()
            self.addCleanup(x.stop)
        with mock.patch.object(builder, "build_lock") as lock, mock.patch.object(builder, "_run_build") as inner:
            with self.assertRaises(builder.BuildError) as cm:
                builder.run_build(builder.Options(p, 1), builder.Reporter(), game)
        lock.assert_not_called()
        inner.assert_not_called()
        self.assertNotIsInstance(cm.exception, builder.FolderBlocked)     # the data folder itself is fine
        self.assertIn("П р и в е т", str(cm.exception))
        self.assertIn("Extract game files", str(cm.exception))

    def test_a_title_update_build_is_refused_the_same(self):
        """The game does not start from such game files either (Windows, code page 1252: --game_data_root "does
        not exist"), so a Title Update 4 build stops as a base-game build does."""
        p, game = self.t / "data", self.t / NANDU / "game"
        for x in windows() + self.plain_folder_checks():
            x.start()
            self.addCleanup(x.stop)
        with mock.patch.object(builder, "build_lock") as lock, mock.patch.object(builder, "_run_build") as inner:
            with self.assertRaises(builder.BuildError) as cm:
                builder.run_build(builder.Options(p, 1, title_update=str(self.t / "TU4")), builder.Reporter(), game)
        lock.assert_not_called()
        inner.assert_not_called()
        self.assertIs(type(cm.exception), builder.BuildError)
        self.assertEqual(str(cm.exception), datafolder.game_files_unbuildable_message(game, "ñ ú é"))

    def test_the_data_folder_refusal_is_not_access_denied(self):
        p = self.t / NANDU
        for x in windows():
            x.start()
            self.addCleanup(x.stop)
        with self.assertRaises(builder.FolderUnbuildable) as cm:
            builder.run_build(builder.Options(p, 1), builder.Reporter(), p / "game")
        self.assertIsInstance(cm.exception, builder.FolderBlocked)          # --prepare's exit 5 and the dialog
        self.assertNotIn("access", str(cm.exception).lower())

    def test_prepare_ends_with_5_before_anything_is_made(self):
        p = self.t / NANDU / "recompdata"
        out, err = io.StringIO(), io.StringIO()
        patches = windows() + [mock.patch.dict(os.environ, {paths.DATA_ENV: str(p), "RECOMPLAUNCHER": "1"}),
                               mock.patch.object(cli, "utf8_stdio"),
                               mock.patch.object(prepare, "take_build_lock"),
                               mock.patch.object(datafolder, "portable_problem")]
        for x in patches:
            x.start()
            self.addCleanup(x.stop)
        paths.reset_portable()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--prepare"])
        self.assertEqual(code, prepare.EXIT_FOLDER)
        last = out.getvalue().splitlines()[-1]
        self.assertEqual(last, prepare.LINE_FOLDER_CHARS.format(
            root=p, reason=datafolder.portable_reason(), chars="ñ ú é", fix=datafolder.own_folder_fix(plain=True)))
        prepare.take_build_lock.assert_not_called()
        datafolder.portable_problem.assert_not_called()
        self.assertFalse(p.parent.exists())          # nothing made: no P, no downloads folder

    def test_linux_and_plain_paths_are_unchanged(self):
        """No Windows, or a plain path on Windows: check_folder, the build and --prepare see nothing new."""
        p = self.t / NANDU
        with mock.patch.object(datafolder, "IS_WINDOWS", False), \
                mock.patch.object(datafolder, "system_code_page") as read:
            self.assertEqual(datafolder.unbuildable_chars(p), "")
            self.assertNotEqual(datafolder.check_folder(p, writable=False)[0][0], "error")
        read.assert_not_called()
        q = self.t / "plain"
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "in_onedrive", return_value=None), \
                mock.patch.object(datafolder, "system_code_page") as read:
            now = datafolder.check_folder(q, writable=False)
            with mock.patch.object(datafolder, "unbuildable_chars", return_value=""):
                before = datafolder.check_folder(q, writable=False)
        self.assertEqual(now, before)
        read.assert_not_called()


class CommandLineErrors(unittest.TestCase):
    """No exception of a command-line mode reaches the frozen program's error dialog (#1040: a bundled tool that
    raised kept the build waiting for ever)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def script(self, body):
        p = Path(self.tmp.name) / "tool.py"
        p.write_text(body, encoding="utf-8")
        return str(p)

    def test_a_tool_that_raises_ends_with_1_and_its_traceback(self):
        err = io.StringIO()
        with redirect_stderr(err), mock.patch.object(cli, "utf8_stdio"):
            self.assertEqual(cli.main(["--run-script", self.script("raise ValueError('broken tool')\n")]), 1)
        self.assertIn("Traceback", err.getvalue())
        self.assertIn("ValueError: broken tool", err.getvalue())

    def test_without_stderr_still_1(self):
        with mock.patch.object(sys, "stderr", None), mock.patch.object(cli, "utf8_stdio"):
            self.assertEqual(cli.main(["--run-script", self.script("raise ValueError('x')\n")]), 1)

    def test_sys_exit_keeps_its_code(self):
        with mock.patch.object(cli, "utf8_stdio"), self.assertRaises(SystemExit) as cm:
            cli.main(["--run-script", self.script("import sys\nsys.exit(3)\n")])
        self.assertEqual(cm.exception.code, 3)
        r = subprocess.run([sys.executable, str(HERE / "main.py"), "--run-script", self.script("import sys\nsys.exit(3)\n")],
                           cwd=str(HERE), capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 3)
        r = subprocess.run([sys.executable, str(HERE / "main.py"), "--run-script", self.script("raise KeyError('k')\n")],
                           cwd=str(HERE), capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"KeyError", r.stderr)

    def test_every_command_line_mode_is_guarded_and_prepare_keeps_70(self):
        err = io.StringIO()
        with redirect_stderr(err), mock.patch.object(prepare, "main", side_effect=RuntimeError("boom")), \
                mock.patch.object(cli, "utf8_stdio"):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(["--prepare"]), prepare.EXIT_UNEXPECTED)
        self.assertTrue(out.getvalue().splitlines()[-1].startswith("Unexpected error: RuntimeError: boom. Details: "))
        self.assertIn("Traceback", err.getvalue())
        for mode, target in (("--build", "headless_build"), ("--extract", "headless_extract"),
                             ("--dry-run", "dry_run"), ("--live-server", "run_live_server")):
            with self.subTest(mode=mode), redirect_stderr(io.StringIO()), \
                    mock.patch.object(cli, target, side_effect=RuntimeError("boom")):
                self.assertEqual(cli.main([mode, "x"] if mode != "--dry-run" else [mode]), 1)


    def test_extract_refuses_such_a_data_folder_and_extracts_nothing(self):
        from forza_launcher import installer
        root = Path(self.tmp.name) / NANDU
        err = io.StringIO()
        with redirect_stderr(err), mock.patch.object(cli, "utf8_stdio"), \
                mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch.object(installer, "extract_game", side_effect=AssertionError("extracted")):
            self.assertEqual(cli.main(["--extract", "package", "--root", str(root)]), 1)
            self.assertEqual(err.getvalue().strip(),
                             "extraction failed: " + datafolder.unbuildable_message(root, "ñ ú é"))
        self.assertFalse(root.exists())

    def test_extract_changes_its_streams_on_windows_only(self):
        from forza_launcher import installer
        root = Path(self.tmp.name) / "plain"
        for platform, changed in (("win32", True), ("linux", False), ("darwin", False)):
            with self.subTest(platform=platform), redirect_stdout(io.StringIO()), \
                    mock.patch.object(sys, "platform", platform), \
                    mock.patch.object(cli, "utf8_stdio") as utf8, \
                    mock.patch.object(installer, "resolve_package", side_effect=lambda p: Path(p), create=True), \
                    mock.patch.object(installer, "extract_game", return_value=0):
                self.assertEqual(cli.main(["--extract", "package", "--root", str(root)]), 0)
                self.assertEqual(utf8.called, changed)   # Linux and macOS: unchanged

    def test_an_unexpected_prepare_error_logs_into_p_only_when_p_exists(self):
        missing = Path(self.tmp.name) / "P"
        for p, made in ((missing, False), (Path(self.tmp.name), True)):
            out = io.StringIO()
            with self.subTest(p=p.name), redirect_stdout(out), redirect_stderr(io.StringIO()), \
                    mock.patch.object(prepare, "main", side_effect=RuntimeError("boom")), \
                    mock.patch.object(cli, "utf8_stdio"), \
                    mock.patch.object(paths, "portable_root", return_value=p):
                self.assertEqual(cli.main(["--prepare"]), prepare.EXIT_UNEXPECTED)
                last = out.getvalue().splitlines()[-1]
                if made:
                    self.assertEqual(last, prepare.LINE_UNEXPECTED.format(
                        error="RuntimeError: boom", log=p / "config" / "launcher.log"))
                    self.assertTrue((p / "config" / "launcher.log").is_file())
                else:
                    self.assertEqual(last, prepare.LINE_UNEXPECTED.format(error="RuntimeError: boom",
                                                                          log=cli.PREPARE_NO_LOG))
                    self.assertFalse(missing.exists())     # the window's next start would take that P


class TaskFlags(unittest.TestCase):
    def test_the_task_marks_the_refusal_as_unbuildable_and_blocked(self):
        try:
            from PySide6.QtWidgets import QApplication as App
        except ImportError:      # pragma: no cover
            self.skipTest("PySide6 is not installed")
        App.instance() or App([])
        from forza_launcher.ui.workers import Task

        def refuse(task):
            raise builder.FolderUnbuildable("The game cannot be built in X: ...")
        task = Task(refuse, "build")
        with mock.patch("forza_launcher.ui.workers.paths.log_error", return_value="launcher.log"):
            task.run()
        self.assertTrue(task.unbuildable)
        self.assertTrue(task.blocked)


    def test_extract_refuses_such_a_data_folder_before_the_probe_and_extracts_nothing(self):
        try:
            from PySide6.QtWidgets import QApplication as App
        except ImportError:      # pragma: no cover
            self.skipTest("PySide6 is not installed")
        App.instance() or App([])
        from forza_launcher import installer
        from forza_launcher.ui import workers
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / NANDU
            task = workers.extract_task(str(Path(tmp) / "package"), home / "game")
            with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                    mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                    mock.patch.object(datafolder, "probe_writable", side_effect=AssertionError("probed")), \
                    mock.patch.object(installer, "extract_game", side_effect=AssertionError("extracted")), \
                    mock.patch("forza_launcher.ui.workers.paths.log_error", return_value="launcher.log"):
                task.run()
            self.assertTrue(task.unbuildable)          # so "Choose another folder now?" follows, with its title
            self.assertTrue(task.blocked)
            self.assertFalse(home.exists())


class PlainWayOut(unittest.TestCase):
    def test_a_folder_of_its_own_is_never_told_to_use_the_usual_folders(self):
        with mock.patch.dict(os.environ, {"SystemDrive": "C:"}):
            for source in (paths.SOURCE_FILE, paths.SOURCE_DIR, paths.SOURCE_ARG, paths.SOURCE_ENV):
                with self.subTest(source=source), mock.patch.object(paths, "portable_source", return_value=source):
                    text = datafolder.own_folder_fix(plain=True)
                    self.assertNotIn("usual folders", text)
                    self.assertIn("none of them", text)
                    if source != paths.SOURCE_ENV:
                        self.assertIn("C:\\ForzaReImagined", text)
                    if source in (paths.SOURCE_FILE, paths.SOURCE_DIR):   # moving C:\...\Forzä keeps its ä
                        self.assertIn("rename it if its own name has one of them", text)
                    self.assertEqual(datafolder.own_folder_fix() == text, False)   # (the old text is unchanged)


class RealFolderNamed(unittest.TestCase):
    def test_a_plain_drive_letter_for_such_a_folder_names_the_real_folder(self):
        """A subst drive (D: for C:\\Users\\José\\Games), a mapped drive or a plain junction: the tools resolve it
        (os.path.realpath does too), so it is refused, and the message says where the characters are."""
        real = "C:\\Users\\José\\Games\\ForzaReImagined"
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch.object(datafolder.os.path, "realpath", return_value=real):
            self.assertEqual(datafolder.unbuildable_chars("D:\\ForzaReImagined"), "é")
            shown = "D:\\ForzaReImagined (that is " + real + ")"
            self.assertIn(datafolder.UNBUILDABLE_START + shown + ":",
                          datafolder.unbuildable_message("D:\\ForzaReImagined", "é"))
            self.assertIn("The game files in " + shown + " cannot be used",
                          datafolder.game_files_unbuildable_message("D:\\ForzaReImagined", "é"))
        self.assertEqual(datafolder.shown_path(real), real)          # the characters already shown: as it is


class RealFolderOfItsOwn(unittest.TestCase):
    """A data folder of its own whose own path is plain but whose real path has the characters (a subst drive, a
    junction): --prepare's exit-5 line and the window's message name both folders."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        self.p = self.t / "D" / "recompdata"                   # as the player gave it: plain
        self.real = self.t / NANDU / "recompdata"              # where it really is
        realpath = os.path.realpath

        def resolve(path, *a, **k):                            # the subst drive D: for the accented folder
            text = str(path)
            plain = str(self.t / "D")
            return str(self.t / NANDU) + text[len(plain):] if text.startswith(plain) else realpath(path, *a, **k)
        patches = windows() + [mock.patch.object(datafolder.os.path, "realpath", side_effect=resolve),
                               mock.patch.dict(os.environ, {paths.DATA_ENV: str(self.p)})]
        for x in patches:
            x.start()
            self.addCleanup(x.stop)
        paths.reset_portable()
        self.addCleanup(paths.reset_portable)

    def test_prepare_names_the_real_folder_in_its_last_line(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()), mock.patch.object(cli, "utf8_stdio"), \
                mock.patch.object(prepare, "take_build_lock") as lock:
            self.assertEqual(cli.main(["--prepare"]), prepare.EXIT_FOLDER)
        self.assertEqual(out.getvalue().splitlines()[-1], prepare.LINE_FOLDER_CHARS.format(
            root=f"{self.p} (that is {self.real})", reason=datafolder.portable_reason(), chars="ñ ú é",
            fix=datafolder.own_folder_fix(plain=True)))
        lock.assert_not_called()
        self.assertFalse(self.p.parent.exists())
        self.assertFalse(self.real.parent.exists())

    def test_the_window_names_the_real_folder(self):
        try:
            from forza_launcher.ui import window
        except ImportError:      # pragma: no cover
            self.skipTest("PySide6 is not installed")
        with mock.patch.object(datafolder, "portable_problem", side_effect=AssertionError("probed")):
            text = window.data_folder_unusable(self.p)
        self.assertIn(f"keeps its settings and saves in {self.p} (that is {self.real}) "
                      f"({datafolder.portable_reason()}), ", text)
        self.assertFalse(self.p.parent.exists())

    def test_a_real_path_that_cannot_be_read_shows_the_path_as_given(self):
        """A share that is gone or a path Windows refuses: realpath raises, and the message keeps the folder as
        the player gave it (no error in its place)."""
        for error in (OSError(53, "The network path was not found"), ValueError("embedded null character")):
            with self.subTest(error=type(error).__name__), \
                    mock.patch.object(datafolder.os.path, "realpath", side_effect=error):
                self.assertEqual(datafolder.shown_path("Z:\\Forza"), "Z:\\Forza")
                self.assertEqual(datafolder.non_ascii_chars("Z:\\Forza"), "")


class Invisible(unittest.TestCase):
    def test_characters_that_would_not_be_seen_get_their_code(self):
        self.assertEqual(datafolder.non_ascii_chars("C:\\Games\\a\u00a0b"), "U+00A0")          # no-break space
        self.assertEqual(datafolder.non_ascii_chars("C:\\Games\\a\u200bb"), "U+200B")          # zero width
        self.assertEqual(datafolder.non_ascii_chars("C:\\Games\\Jose\u0301"), "U+0301")        # a combining accent
        self.assertEqual(datafolder.non_ascii_chars("C:\\Games\\José"), "é")

    def test_no_example_when_the_folder_is_the_one_it_would_suggest(self):
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "suggested_folder",
                                  return_value=Path("C:\\Users\\José\\AppData\\Local\\ForzaReImagined")), \
                mock.patch.object(datafolder.paths, "portable_root", return_value=None), \
                mock.patch.dict(os.environ, {"SystemDrive": "C:"}):
            text = datafolder._choose_other("C:\\ForzaReImagined", windows=True)
            self.assertEqual(text, f"Choose another folder in {datafolder.CHANGE_FOLDER_UI}, then press Build again.")
            self.assertEqual(datafolder._choose_other("D:\\x", windows=True),
                             f"Choose another folder in {datafolder.CHANGE_FOLDER_UI}, for example C:\\ForzaReImagined, "
                             "then press Build again.")
            self.assertEqual(datafolder._choose_other("D:\\x"),
                             f"Or choose another folder in {datafolder.CHANGE_FOLDER_UI}, for example "
                             "C:\\ForzaReImagined.")


class ToolOutput(unittest.TestCase):
    def test_a_line_that_is_not_utf8_is_read_in_the_code_page(self):
        self.assertEqual(builder.decode_output_line("Привет ñ\r\n".encode("utf-8")), "Привет ñ\n")
        self.assertEqual(builder.decode_output_line("p-ñandú été\r\n".encode("cp1252"), ansi="cp1252"),
                         "p-ñandú été\n")
        self.assertEqual(builder.decode_output_line(b"\xff\xfe\n", ansi="ascii"), "\ufffd\ufffd\n")   # never fails

    @unittest.skipIf(sys.platform == "win32", "the Linux start of the build's programs")
    def test_linux_reads_programs_as_before(self):
        seen = {}

        class Proc:
            pid = 1

            def __init__(self):
                self.stdout = io.StringIO("")

            def wait(self):
                return 0

            def poll(self):
                return 0
        with mock.patch.object(builder.subprocess, "Popen", lambda cmd, **kw: seen.update(kw) or Proc()):
            builder.run(["true"], ".", None, builder.Reporter())
        self.assertEqual((seen["text"], seen["encoding"], seen["errors"], seen["bufsize"]),
                         (True, "utf-8", "replace", 1))

    def test_the_windows_reader_on_any_system(self):
        """builder.run as on Windows (bytes, decoded per line), with the code page played by cp1252."""
        lines = []

        class Rep(builder.Reporter):
            def log(self, text):
                lines.append(text)

        class Proc:
            pid = 1

            def __init__(self, data):
                self.stdout = io.BytesIO(data)

            def wait(self):
                return 0

            def poll(self):
                return 0
        data = "Привет\r\n".encode("utf-8") + "p-ñandú été\r\n".encode("cp1252") + b"one\rtwo\n[3/9] x\n"
        seen = {}
        with mock.patch.object(builder, "IS_WIN", True), mock.patch.object(builder, "ANSI_CODEC", "cp1252"), \
                mock.patch.object(builder.subprocess, "Popen", lambda cmd, **kw: seen.update(kw) or Proc(data)):
            builder.run(["tool"], ".", None, Rep())
        self.assertFalse(seen["text"])
        self.assertEqual(lines[1:], ["Привет", "p-ñandú été", "one", "two", "[3/9] x"])   # a lone CR as before

    def test_bundled_tools_write_utf8_on_windows_only(self):
        with mock.patch.object(cli, "utf8_stdio") as utf8, mock.patch.object(cli, "run_live_server"):
            cli.main(["--run-script", "tool.py"])
        self.assertEqual(utf8.called, sys.platform == "win32")


try:
    from PySide6.QtWidgets import QApplication, QMessageBox
except ImportError:      # pragma: no cover
    QApplication = None


class FakeBox:
    """QMessageBox as the Setup page uses it, recording what it was told; the player presses `press`."""
    made = []
    AcceptRole = getattr(QMessageBox, "AcceptRole", 0) if QApplication else 0
    RejectRole = getattr(QMessageBox, "RejectRole", 1) if QApplication else 1
    DestructiveRole = getattr(QMessageBox, "DestructiveRole", 2) if QApplication else 2
    Cancel, Yes, No = "Cancel", "Yes", "No"
    press = "Cancel"

    def __init__(self, parent=None):
        self.texts, self.buttons, self.default = [], {}, None
        FakeBox.made.append(self)

    def setWindowTitle(self, text):
        self.texts.append(text)

    def setText(self, text):
        self.texts.append(text)

    def setInformativeText(self, text):
        self.texts.append(text)

    def addButton(self, what, role=None):
        self.buttons[what] = object()
        return self.buttons[what]

    def setDefaultButton(self, button):
        self.default = button

    def exec(self):
        return 0

    def clickedButton(self):
        return self.buttons.get(FakeBox.press)


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from forza_launcher.config import Config
        from forza_launcher.ui.window import MainWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        patches = [mock.patch("forza_launcher.paths.config_dir", return_value=self.t / "config"),
                   mock.patch("forza_launcher.paths.portable_root", return_value=None)]
        for x in patches:
            x.start()
            self.addCleanup(x.stop)
        cfg = Config(self.t / "config" / "launcher.json")
        cfg.gpu["checked"] = True
        cfg.loaded = True
        cfg.d["check_updates"] = False
        cfg.advanced["data_root"] = str(self.t / NANDU)
        self.win = MainWindow(cfg)
        self.addCleanup(self.win.close)
        self.setup = self.win.setup
        FakeBox.made.clear()

    def test_a_refused_build_keeps_no_access_denied(self):
        from types import SimpleNamespace
        for unbuildable, kept in ((True, ""), (False, str(self.t / NANDU))):
            with self.subTest(unbuildable=unbuildable):
                self.setup.cfg.advanced["blocked_root"] = ""
                self.setup.task = SimpleNamespace(name="build", blocked=True, unbuildable=unbuildable, busy=False,
                                                  warning=False, isRunning=lambda: False)
                self.setup._bar, self.setup._cancel_btn, self.setup._msg = self.setup.bar3, None, self.setup.status3
                with mock.patch("forza_launcher.ui.pages.QMessageBox.question",
                                return_value=QMessageBox.No) as asked:
                    self.setup._finished(False, "The game cannot be built in X: ...")
                self.assertEqual(self.setup.cfg.advanced["blocked_root"], kept)
                asked.assert_called_once()           # "Choose another folder now?" is still asked
                self.assertEqual(asked.call_args[0][1],
                                 "The folder cannot be used" if unbuildable else "The folder is blocked")

    def test_change_folder_says_so_and_copies_by_default(self):
        game = self.t / NANDU / "game"
        game.mkdir(parents=True)
        (game / "default.xex").write_bytes(b"x")
        FakeBox.press = "Cancel"
        with mock.patch("forza_launcher.ui.pages.QMessageBox", FakeBox), \
                mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252):
            self.setup.change_folder(self.t / "plain")
        box = FakeBox.made[-1]
        self.assertIn("Their folder's path has characters that the build tools cannot read on this PC (ñ ú é): "
                      "copy them.", " ".join(box.texts))
        self.assertIs(box.default, box.buttons["Copy them"])
        FakeBox.made.clear()
        with mock.patch("forza_launcher.ui.pages.QMessageBox", FakeBox), \
                mock.patch.object(datafolder, "IS_WINDOWS", False):
            self.setup.change_folder(self.t / "plain")       # unchanged: no sentence, no default set
        box = FakeBox.made[-1]
        self.assertNotIn("cannot read", " ".join(box.texts))
        self.assertIsNone(box.default)

    def play(self, game_root, windows=True):
        """Play with an installed game: what start_game shows, and whether it went on to check the game files."""
        from types import SimpleNamespace
        from forza_launcher import builder as b, game, installer
        self.setup.cfg.advanced["data_root"] = str(self.t / "plain data")
        self.setup.cfg["game_root"] = str(game_root)
        shown = []
        with mock.patch.object(datafolder, "IS_WINDOWS", windows), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch.object(self.win, "carry_failure_cleared", return_value=True), \
                mock.patch.object(game, "find_game", return_value=(SimpleNamespace(dir=self.t / "runtime"), [])), \
                mock.patch.object(b, "cpu_blocker", return_value=""), \
                mock.patch.object(installer, "check_game_folder", return_value=(False, "checked")) as checked, \
                mock.patch.object(self.win.play, "show_message", lambda text, err=False: shown.append(text)):
            self.win.start_game()
        return shown, checked.called

    def test_play_refuses_a_data_folder_with_such_characters_before_any_question(self):
        from types import SimpleNamespace
        self.setup.cfg.advanced["data_root"] = str(self.t / NANDU)
        asked = []
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch.object(self.win, "carry_failure_cleared", lambda: asked.append(1) or True), \
                mock.patch.object(self.win.play, "show_message", lambda text, err=False: asked.append(text)):
            self.win.start_game()
        self.assertEqual(len(asked), 1)                      # no saves question first ("new career" is final)
        self.assertTrue(asked[0].startswith(datafolder.UNBUILDABLE_START + str(self.t / NANDU)), asked)
        self.assertFalse(self.win.running())

    def test_use_this_folder_refuses_such_game_files(self):
        game = self.t / "copies" / NANDU / "game"
        game.mkdir(parents=True)
        (game / "default.xex").write_bytes(b"x")
        self.setup.cfg["game_root"] = ""
        self.setup.cfg.advanced["data_root"] = str(self.t / "plain data")   # (with such a data folder: below)
        self.setup.pkg.setText(str(game))
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch("forza_launcher.ui.workers.verify_task",          # (fails at once, never a task
                           side_effect=AssertionError("the folder was taken")) as verify:  # left running)
            self.setup._use_game_files()
        verify.assert_not_called()
        self.assertEqual(self.setup.cfg["game_root"], "")
        self.assertIn(datafolder.game_files_unbuildable_message(game, "ñ ú é"), self.setup.msg1.text())
        self.assertIn("choose your Games on Demand package or disc and press Extract game files",
                      datafolder.GAME_FILES_WAY_OUT)

    def test_with_both_folders_accented_nothing_is_extracted_and_the_data_folder_is_named(self):
        """An account named José: the downloaded game and the usual data folder both under it. Neither way out
        of the game files' refusal may lead to a second refusal: the data folder is named first."""
        from forza_launcher import installer
        from forza_launcher.ui import workers
        home = self.t / NANDU                               # the data folder (setUp)
        game = self.t / "copies" / NANDU / "game"
        game.mkdir(parents=True)
        (game / "default.xex").write_bytes(b"x")
        package = self.t / "copies" / NANDU / "4D5309C9" / "00007000" / "FH1"
        package.parent.mkdir(parents=True)
        package.write_bytes(b"package")
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch.object(installer, "resolve_package", return_value=None), \
                mock.patch.object(workers, "verify_task", side_effect=AssertionError("the files were taken")), \
                mock.patch.object(workers, "extract_task", side_effect=AssertionError("extracted")):
            refused = datafolder.unbuildable_message(home, "ñ ú é")
            for chosen in (game, package):
                with self.subTest(chosen=chosen.name):
                    self.setup.cfg["game_root"] = ""
                    self.setup.pkg.setText(str(chosen))
                    self.setup._use_game_files()
                    self.assertEqual(self.setup.msg1.text().count(datafolder.UNBUILDABLE_START), 1)
                    self.assertIn(refused, self.setup.msg1.text())
                    self.assertEqual(self.setup.cfg["game_root"], "")
                    self.assertFalse((home / "game").exists())
        plain = self.t / "plain data"                       # after Change folder to a plain folder
        self.setup.cfg.advanced["data_root"] = str(plain)
        self.setup.pkg.setText(str(package))
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch.object(installer, "resolve_package", return_value=None), \
                mock.patch.object(workers, "extract_task", return_value="task") as extract, \
                mock.patch.object(self.setup, "_start") as started:
            self.setup._use_game_files()
            extract.assert_called_once_with(str(package), plain / "game")
            self.assertEqual(started.call_args[0][0], "task")
            self.assertEqual(datafolder.play_blocker(self.setup.cfg), "")

    def test_a_folder_of_its_own_with_such_characters_closes_the_window_before_anything(self):
        from forza_launcher.ui import window
        p = self.t / "rl" / NANDU / "recompdata"
        p.parent.mkdir(parents=True)
        shown = []
        hooks = sys.excepthook, __import__("threading").excepthook
        try:
            with mock.patch.dict(os.environ, {paths.DATA_ENV: str(p)}), \
                    mock.patch.object(datafolder, "IS_WINDOWS", True), \
                    mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                    mock.patch.object(window, "QApplication"), \
                    mock.patch.object(window.cleanenv, "restore_process_environment"), \
                    mock.patch.object(window.browser, "install"), \
                    mock.patch.object(window.QMessageBox, "critical", lambda *a: shown.append(a[2])), \
                    mock.patch.object(datafolder, "portable_problem") as probe, \
                    mock.patch.object(window, "carry_over", side_effect=AssertionError("copied into it")):
                with mock.patch("forza_launcher.paths.portable_root", return_value=p):
                    self.assertEqual(window.run([]), 1)
        finally:
            sys.excepthook, __import__("threading").excepthook = hooks
        probe.assert_not_called()                           # (the probe would write P/config)
        self.assertFalse(p.exists())
        self.assertEqual(len(shown), 1)
        self.assertIn("ñ ú é", shown[0])
        self.assertIn("The launcher closes now, so that nothing is copied or written there.", shown[0])

    def test_play_refuses_game_files_in_such_a_folder(self):
        game = self.t / NANDU / "game"
        shown, went_on = self.play(game)
        self.assertEqual(shown, [datafolder.game_files_unbuildable_message(game, "ñ ú é")])
        self.assertFalse(went_on)                                # nothing else, no game started
        self.assertFalse(self.win.running())

    def test_play_with_plain_game_files_and_on_linux_goes_on_as_before(self):
        shown, went_on = self.play(self.t / "plain" / "game")
        self.assertEqual((shown, went_on), (["checked"], True))
        shown, went_on = self.play(self.t / NANDU / "game", windows=False)
        self.assertEqual((shown, went_on), (["checked"], True))

    def test_the_move_offer_never_suggests_such_a_folder(self):
        FakeBox.press = "Keep this folder"
        local = Path("C:\\Users\\José\\AppData\\Local\\ForzaReImagined")
        with mock.patch("forza_launcher.ui.pages.QMessageBox", FakeBox), \
                mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch.object(datafolder, "is_legacy_default", return_value=True), \
                mock.patch.object(datafolder, "in_onedrive", return_value="it is in OneDrive"), \
                mock.patch.object(datafolder, "local_data_home", return_value=local), \
                mock.patch.object(datafolder, "suggested_folder", return_value=local), \
                mock.patch.dict(os.environ, {"SystemDrive": "C:"}):
            self.setup.cfg.advanced["data_root"] = ""
            self.setup.offer_move()
        text = " ".join(FakeBox.made[-1].texts)
        self.assertIn("A safer folder is C:\\ForzaReImagined.", text)       # (not "the new default")
        self.assertNotIn("José", text.split("A safer folder is", 1)[1])      # (the current folder may be one)


@unittest.skipUnless(sys.platform == "win32", "the real Windows registry, junctions and pipes")
class OnWindows(unittest.TestCase):
    def setUp(self):
        self.code_page = datafolder.system_code_page()
        print(f"\nsystem code page (registry ACP): {self.code_page}", file=sys.stderr)
        if self.code_page == datafolder.UTF8_CODE_PAGE:
            self.skipTest("this PC's system code page is UTF-8: such folders are allowed here")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def env(self, data):
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "SystemRoot", "WINDIR", "TEMP",
                                                            "TMP", "COMSPEC", "PATHEXT", "SystemDrive")}
        t = Path(self.tmp.name)
        env.update(APPDATA=str(t / "appdata"), LOCALAPPDATA=str(t / "local"), USERPROFILE=str(t / "user"),
                   PYTHONPATH=str(HERE), PYTHONIOENCODING="cp1252:strict")
        env[paths.DATA_ENV] = str(data)
        return env

    def test_prepare_refuses_such_folders_through_a_pipe(self):
        for name in (NANDU, CYRILLIC):
            with self.subTest(name=name):
                data = Path(self.tmp.name) / name / "datos"
                data.parent.mkdir()
                r = subprocess.run([sys.executable, str(HERE / "main.py"), "--prepare"], cwd=str(HERE),
                                   capture_output=True, timeout=120, env=self.env(data))
                out = r.stdout.decode("utf-8")            # strict: anything else than UTF-8 fails here
                self.assertEqual(r.returncode, prepare.EXIT_FOLDER, out + r.stderr.decode("utf-8", "replace"))
                last = out.splitlines()[-1]
                self.assertTrue(last.startswith(f"The data folder {data} ("), last)
                self.assertIn("cannot read on this PC: " + " ".join(dict.fromkeys(c for c in name if ord(c) > 127)),
                              last)
                self.assertFalse(data.exists())
                self.assertFalse((data / "downloads").exists())

    def test_a_junction_with_a_plain_name_is_refused_too(self):
        import _winapi
        real = Path(self.tmp.name) / NANDU
        real.mkdir()
        link = Path(self.tmp.name) / "plain-junction"
        _winapi.CreateJunction(str(real), str(link))
        self.assertEqual(datafolder.unbuildable_chars(link), "ñ ú é")

    def test_a_bundled_tool_prints_utf8_through_a_pipe(self):
        script = Path(self.tmp.name) / "hello.py"
        script.write_text('print("Привет p-ñandú été")\n', encoding="utf-8")
        r = subprocess.run([sys.executable, str(HERE / "main.py"), "--run-script", str(script)], cwd=str(HERE),
                           capture_output=True, timeout=120, env=self.env(Path(self.tmp.name) / "P"))
        self.assertEqual(r.stdout.decode("utf-8").strip(), "Привет p-ñandú été")

    def test_a_program_writing_the_code_page_is_logged_with_the_real_letters(self):
        lines = []

        class Rep(builder.Reporter):
            def log(self, text):
                lines.append(text)
        code = "import sys; sys.stdout.buffer.write('p-ñandú été\\r\\n'.encode('mbcs')); sys.stdout.flush()"
        builder.run([sys.executable, "-c", code], self.tmp.name, None, Rep())
        self.assertIn("p-ñandú été", lines)


if __name__ == "__main__":
    unittest.main()
