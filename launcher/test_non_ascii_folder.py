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
        self.assertIn(datafolder.own_folder_fix(), text)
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

    def test_game_files_kept_in_such_a_folder_stop_the_build_too(self):
        p, game = self.t / "data", self.t / CYRILLIC / "game"
        for x in windows():
            x.start()
            self.addCleanup(x.stop)
        with mock.patch.object(builder, "build_lock") as lock, mock.patch.object(builder, "_run_build") as inner, \
                mock.patch.object(datafolder, "probe_writable", return_value=None), \
                mock.patch.object(datafolder, "in_onedrive", return_value=None), \
                mock.patch.object(builder.build_env, "free_disk", return_value=100 * 2 ** 30):
            with self.assertRaises(builder.BuildError) as cm:
                builder.run_build(builder.Options(p, 1), builder.Reporter(), game)
        lock.assert_not_called()
        inner.assert_not_called()
        self.assertIn("П р и в е т", str(cm.exception))
        self.assertIn("Extract game files", str(cm.exception))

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
            root=p, reason=datafolder.portable_reason(), chars="ñ ú é", fix=datafolder.own_folder_fix()))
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

    def test_bundled_tools_write_utf8_on_windows_only(self):
        with mock.patch.object(cli, "utf8_stdio") as utf8, mock.patch.object(cli, "run_live_server"):
            cli.main(["--run-script", "tool.py"])
        self.assertEqual(utf8.called, sys.platform == "win32")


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
