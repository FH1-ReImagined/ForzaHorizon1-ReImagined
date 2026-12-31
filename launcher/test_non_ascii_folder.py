"""#1040: on Windows a data folder whose path the build tools and the game cannot read is refused before any
download; since the code generator and the game ask for the UTF-8 code page, only where Windows (or Wine) is too old
to honour that. python3 -m unittest launcher/test_non_ascii_folder.py

The rule runs everywhere with Windows played (IS_WINDOWS, the code page, the Windows build and Wine given). The
refusal's own tests play a Windows older than version 1903 (setUpModule), where it stays; class Narrowed plays each
row of the rule. The end-to-end cases (the real registry and Windows version, a junction, the launcher through a
pipe, a real exe's manifest) run on the Windows CI job."""
import contextlib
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
import isolated_home  # noqa: E402,F401
from forza_launcher import builder, cli, datafolder, paths, prepare  # noqa: E402

NANDU = "p-ñandú été"
CYRILLIC = "Привет"


REAL_WINDOWS_BUILD, REAL_WINE_VERSION = datafolder.windows_build, datafolder.wine_version
OLD_WINDOWS = 17763          # Windows 10 version 1809: ignores the UTF-8 code page of a manifest
_MODULE_PATCHES = []


def setUpModule():
    """The refusal's tests play a Windows older than version 1903 (and not Wine), on any system."""
    for x in (mock.patch.object(datafolder, "windows_build", return_value=OLD_WINDOWS),
              mock.patch.object(datafolder, "wine_version", return_value=None)):
        x.start()
        _MODULE_PATCHES.append(x)


def tearDownModule():
    while _MODULE_PATCHES:
        _MODULE_PATCHES.pop().stop()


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


def played(code_page=1252, build=OLD_WINDOWS, wine=None):
    """This PC played: Windows, its code page, its build and Wine (None: not Wine)."""
    return [mock.patch.object(datafolder, "IS_WINDOWS", True),
            mock.patch.object(datafolder, "system_code_page", return_value=code_page),
            mock.patch.object(datafolder, "windows_build", return_value=build),
            mock.patch.object(datafolder, "wine_version", return_value=wine)]


def started(test, patches):
    for x in patches:
        x.start()
        test.addCleanup(x.stop)


class Narrowed(unittest.TestCase):
    """Each row of the rule (docs/launcher.md, #1040): where the code generator's and the game's UTF-8 code page
    works, such a folder is allowed; where it cannot, it stays refused and the message says why."""
    P = "C:\\Games\\" + NANDU

    def chars(self, **pc):
        with contextlib.ExitStack() as stack:
            for x in played(**pc):
                stack.enter_context(x)
            return datafolder.unbuildable_chars(self.P), datafolder.utf8_reach()

    def test_windows_10_1903_and_newer_allow_it(self):
        for build in (18362, 19045, 20348, 22631, 26100):
            with self.subTest(build=build):
                self.assertEqual(self.chars(build=build), ("", (datafolder.MANIFEST_UTF8, "")))

    def test_an_older_windows_refuses_it_and_says_so(self):
        for build in (7601, 9600, 17134, 17763, 18361):
            with self.subTest(build=build):
                chars, (how, why) = self.chars(build=build)
                self.assertEqual((chars, how), ("ñ ú é", ""))
                self.assertEqual(why, datafolder.WINDOWS_TOO_OLD.format(build=build))
                self.assertIn("needs Windows 10 version 1903 or newer", why)
                self.assertNotIn("update", why)       # Server 2019 / LTSC 2019 (17763) never get version 1903

    def test_a_windows_version_that_cannot_be_read_refuses_it(self):
        chars, (how, why) = self.chars(build=None)
        self.assertEqual((chars, how, why), ("ñ ú é", "", datafolder.WINDOWS_UNKNOWN))

    def test_a_utf8_system_code_page_allows_it_on_any_windows(self):
        for build in (7601, 17763, None, 22631):
            with self.subTest(build=build):
                self.assertEqual(self.chars(code_page=65001, build=build), ("", (datafolder.SYSTEM_UTF8, "")))
        self.assertEqual(self.chars(code_page=65001, wine="6.0"), ("", (datafolder.SYSTEM_UTF8, "")))

    def test_a_code_page_that_cannot_be_read_leaves_it_to_the_windows_version(self):
        self.assertEqual(self.chars(code_page=None, build=22631)[0], "")
        self.assertEqual(self.chars(code_page=None, build=17763)[0], "ñ ú é")

    def test_wine_7_7_and_newer_allow_it_whatever_windows_it_plays(self):
        for version in ("7.7", "7.22", "8.0-rc1", "9.0", "10.0 (Staging)", "11.4"):
            with self.subTest(version=version):
                self.assertEqual(self.chars(wine=version, build=7601), ("", (datafolder.MANIFEST_UTF8, "")))

    def test_an_older_wine_refuses_it_even_when_it_plays_windows_10(self):
        for version in ("5.0", "6.0.4", "7.0", "7.6"):
            with self.subTest(version=version):
                chars, (how, why) = self.chars(wine=version, build=19045)
                self.assertEqual((chars, how), ("ñ ú é", ""))
                self.assertEqual(why, datafolder.WINE_TOO_OLD.format(version=version))
        for version in ("", "unknown", "wine"):
            with self.subTest(version=version):
                self.assertEqual(self.chars(wine=version, build=19045),
                                 ("ñ ú é", ("", datafolder.WINE_UNKNOWN)))

    def test_plain_paths_and_other_systems_read_nothing(self):
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "utf8_reach", side_effect=AssertionError("read")):
            self.assertEqual(datafolder.unbuildable_chars("C:\\Games\\Forza [1] ;%"), "")
        with mock.patch.object(datafolder, "IS_WINDOWS", False), \
                mock.patch.object(datafolder, "utf8_reach", side_effect=AssertionError("read")):
            self.assertEqual(datafolder.unbuildable_chars(self.P), "")
            self.assertEqual(datafolder.unbuildable_chars("C:\\Games\\a\udc80b"), "")

    def test_half_a_character_is_refused_everywhere_on_windows(self):
        p = "C:\\Games\\" + NANDU + "\udc80"
        for pc in (dict(build=22631), dict(code_page=65001), dict(wine="9.0"), dict(build=17763)):
            with self.subTest(**pc), contextlib.ExitStack() as stack:
                for x in played(**pc):
                    stack.enter_context(x)
                self.assertEqual(datafolder.unbuildable_chars(p), "U+DC80")
                why = datafolder.refusal_reason("U+DC80")
                self.assertEqual(why, "U+DC80 is half of a character, not text that any program can be given: "
                                      "rename the folder that has it.")
                self.assertIn(why, datafolder.unbuildable_message(p, "U+DC80"))
        self.assertEqual(datafolder.not_text_chars(self.P), "")
        # (not side by side: Windows reads a high half followed by a low half as one character)
        self.assertEqual(datafolder.non_ascii_chars("C:\\x\ud800y\udc80"), "U+D800 U+DC80")
        self.assertTrue(datafolder.refusal_reason("U+D800 U+DC80").startswith("U+D800 U+DC80 are half"))

    def test_other_alphabets_signs_and_emoji_are_allowed_where_utf8_works(self):
        with contextlib.ExitStack() as stack:
            for x in played(build=22631):
                stack.enter_context(x)
            for name in (CYRILLIC, "ゲーム", "Ann’s – €5", "a\u00a0b", "José\u0301", "🏎 forza", "Ελληνικά"):
                with self.subTest(name=name):
                    self.assertEqual(datafolder.unbuildable_chars("C:\\Games\\" + name), "")

    def test_every_message_says_why(self):
        started(self, played(build=17763) + [mock.patch.object(datafolder.paths, "portable_root",
                                                                return_value=None)])
        why = datafolder.WINDOWS_TOO_OLD.format(build=17763)
        self.assertIn("ñ ú é. " + why + " Choose another folder", datafolder.unbuildable_message(self.P, "ñ ú é"))
        self.assertIn("ñ ú é. " + why + " In Setup > Game files",
                      datafolder.game_files_unbuildable_message(self.P, "ñ ú é"))
        self.assertEqual(datafolder.check_folder(self.P)[0], ("error", datafolder.unbuildable_message(self.P,
                                                                                                         "ñ ú é")))

    def test_the_windows_build_is_read_from_kernel32s_version(self):
        self.assertEqual(REAL_WINDOWS_BUILD(read=lambda: 22631), 22631)
        self.assertEqual(REAL_WINDOWS_BUILD(read=lambda: "19045"), 19045)
        for bad in (lambda: None, lambda: "x", lambda: 0):
            self.assertIsNone(REAL_WINDOWS_BUILD(read=bad))

        def fails():
            raise OSError("no")
        self.assertIsNone(REAL_WINDOWS_BUILD(read=fails))
        fake = mock.Mock(platform_version=(10, 0, 18362), build=9200)   # (the field a shim can lower: not used)
        with mock.patch.object(sys, "getwindowsversion", return_value=fake, create=True):
            self.assertEqual(REAL_WINDOWS_BUILD(), 18362)
        if sys.platform != "win32":
            self.assertIsNone(REAL_WINDOWS_BUILD())                  # (no sys.getwindowsversion here)

    @unittest.skipIf(sys.platform == "win32", "Wine is looked for in Windows' own ntdll there")
    def test_no_wine_outside_windows(self):
        self.assertIsNone(REAL_WINE_VERSION())
        self.assertEqual(REAL_WINE_VERSION(read=lambda: "9.0"), "9.0")


class PlayAnOlderGame(unittest.TestCase):
    """(d): a forza.exe built before the UTF-8 code page was in its manifest (an earlier launcher; "Play anyway" on a
    stale build, a game set in Advanced settings or a checkout's build) cannot start from such a folder where only
    that manifest makes it work: Play and Prebuild shaders ask for the rebuild instead."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        self.exe = self.t / "runtime" / "forza.exe"
        self.exe.parent.mkdir()
        self.exe.write_bytes(b"MZ")

    def cfg(self, home, game=None):
        from types import SimpleNamespace
        return SimpleNamespace(data_home=lambda: Path(home), game_files=lambda: Path(game or Path(home) / "game"))

    def blocker(self, home, game=None, utf8=False, source="the launcher's build", **pc):
        from types import SimpleNamespace
        install = SimpleNamespace(exe=self.exe, dir=self.exe.parent, source=source)
        with contextlib.ExitStack() as stack:
            for x in played(**pc):
                stack.enter_context(x)
            seen = stack.enter_context(mock.patch.object(datafolder.pe_manifest, "utf8_code_page",
                                                         return_value=utf8))
            text = datafolder.play_blocker(self.cfg(home, game), install)
        return text, seen.called

    def test_an_older_game_in_such_a_data_folder_asks_for_the_rebuild(self):
        home = self.t / NANDU
        text, read = self.blocker(home, build=22631)
        self.assertTrue(read)
        self.assertEqual(text, datafolder.old_game_message(self.exe, home, "ñ ú é"))
        self.assertTrue(text.startswith(datafolder.OLD_GAME_START + str(home) + ": "), text)
        self.assertTrue(text.endswith("Rebuild the game in Setup > Build, then press Play."), text)

    def test_an_older_game_with_its_game_files_in_such_a_folder_too(self):
        home, game = self.t / "plain", self.t / CYRILLIC / "game"
        text, _read = self.blocker(home, game, wine="9.0")
        self.assertEqual(text, datafolder.old_game_message(self.exe, game, "П р и в е т"))

    def test_a_game_set_in_advanced_settings_is_told_how_to_go_on(self):
        from forza_launcher import game
        for source in (game.SET_IN_ADVANCED, game.CHECKOUT_BUILD):
            with self.subTest(source=source):
                text, _read = self.blocker(self.t / NANDU, source=source, build=22631)
                self.assertTrue(text.endswith(datafolder.OLD_GAME_OUTSIDE), text)

    def test_a_game_with_the_utf8_code_page_starts(self):
        self.assertEqual(self.blocker(self.t / NANDU, utf8=True, build=22631), ("", True))

    def test_an_exe_that_cannot_be_read_counts_as_older(self):
        text, _read = self.blocker(self.t / NANDU, utf8=None, build=22631)
        self.assertTrue(text.startswith(datafolder.OLD_GAME_START), text)

    def test_the_text_does_not_guess_who_built_the_game(self):
        """No manifest, an exe that cannot be read (an antivirus holding it) or a developer's own build: the text
        says what was seen, not "built by an earlier launcher"."""
        from forza_launcher import game
        for utf8, source in ((False, ""), (None, ""), (False, game.SET_IN_ADVANCED), (False, game.CHECKOUT_BUILD)):
            with self.subTest(utf8=utf8, source=source):
                text, _read = self.blocker(self.t / NANDU, utf8=utf8, source=source, build=22631)
                self.assertIn(f"and {self.exe} does not ask for it (or could not be read). ", text)
                self.assertIn("only a game that asks for the UTF-8 code page can read on this PC (ñ ú é)", text)
                self.assertNotIn("earlier", text)

    def test_a_game_folder_with_such_letters_is_counted_too(self):
        """A game folder set in Advanced settings (forza.toml is there) with letters outside ASCII, the data folder
        and game files plain: an exe without the UTF-8 code page is refused for that folder."""
        from types import SimpleNamespace
        from forza_launcher import game
        gdir = self.t / CYRILLIC / "runtime"
        exe = gdir / "forza.exe"
        install = SimpleNamespace(exe=exe, dir=gdir, source=game.SET_IN_ADVANCED)
        cfg = self.cfg(self.t / "plain")
        started(self, played(build=22631))
        with mock.patch.object(datafolder.pe_manifest, "utf8_code_page", return_value=False):
            text = datafolder.play_blocker(cfg, install)
        self.assertEqual(text, datafolder.old_game_message(exe, gdir, "П р и в е т", outside=True))
        with mock.patch.object(datafolder.pe_manifest, "utf8_code_page", return_value=True):
            self.assertEqual(datafolder.play_blocker(cfg, install), "")
        with mock.patch.object(game, "find_game", return_value=(install, [])), \
                mock.patch.object(datafolder.pe_manifest, "utf8_code_page", return_value=False):
            self.assertEqual(datafolder.play_blocker(cfg), text)          # the game Play finds, the same

    def test_linux_is_never_touched_by_play_even_with_a_new_windows_read(self):
        """IS_WINDOWS False with a Windows 11 build: no exe is read and nothing refused (only the gate keeps it)."""
        from forza_launcher import game
        with contextlib.ExitStack() as stack:
            for x in played(build=22631)[1:]:
                stack.enter_context(x)
            stack.enter_context(mock.patch.object(datafolder, "IS_WINDOWS", False))
            stack.enter_context(mock.patch.object(datafolder.pe_manifest, "utf8_code_page",
                                                  side_effect=AssertionError("read")))
            stack.enter_context(mock.patch.object(game, "find_game", side_effect=AssertionError("looked")))
            from types import SimpleNamespace
            install = SimpleNamespace(exe=self.exe, dir=self.t / CYRILLIC, source="")
            self.assertEqual(datafolder.play_blocker(self.cfg(self.t / NANDU, self.t / CYRILLIC)), "")
            self.assertEqual(datafolder.play_blocker(self.cfg(self.t / NANDU), install), "")

    def test_a_utf8_system_code_page_starts_any_build_as_before(self):
        self.assertEqual(self.blocker(self.t / NANDU, code_page=65001, build=17763), ("", False))

    def test_plain_folders_read_no_exe(self):
        self.assertEqual(self.blocker(self.t / "plain", build=22631), ("", False))
        with mock.patch.object(datafolder, "IS_WINDOWS", False), \
                mock.patch.object(datafolder.pe_manifest, "utf8_code_page", side_effect=AssertionError("read")):
            self.assertEqual(datafolder.play_blocker(self.cfg(self.t / NANDU)), "")

    def test_an_older_windows_keeps_the_folder_refusal_first(self):
        home = self.t / NANDU
        text, read = self.blocker(home, build=17763)
        self.assertTrue(text.startswith(f"{datafolder.UNBUILDABLE_START}{home}: "), text)
        self.assertIn(datafolder.WINDOWS_TOO_OLD.format(build=17763), text)
        self.assertFalse(read)

    def test_no_game_yet_leaves_it_to_play(self):
        from forza_launcher import game
        started(self, played(build=22631))
        with mock.patch.object(game, "find_game", return_value=(None, [])), \
                mock.patch.object(datafolder.pe_manifest, "utf8_code_page", side_effect=AssertionError("read")):
            self.assertEqual(datafolder.play_blocker(self.cfg(self.t / NANDU)), "")

    def test_the_game_play_would_start_is_the_one_read(self):
        from types import SimpleNamespace
        from forza_launcher import game
        started(self, played(build=22631))
        found = SimpleNamespace(exe=self.exe, dir=self.exe.parent, source="")
        with mock.patch.object(game, "find_game", return_value=(found, [])), \
                mock.patch.object(datafolder.pe_manifest, "utf8_code_page", return_value=False) as read:
            self.assertTrue(datafolder.play_blocker(self.cfg(self.t / NANDU)).startswith(datafolder.OLD_GAME_START))
        read.assert_called_once_with(self.exe)

    def test_prebuild_shaders_asks_for_the_rebuild_too(self):
        from types import SimpleNamespace
        from forza_launcher import shader_prebuild
        install = SimpleNamespace(exe=self.exe, dir=self.exe.parent, source="")
        with mock.patch.object(shader_prebuild, "build_problem", return_value=""), \
                mock.patch.object(datafolder, "play_blocker", return_value="rebuild") as blocker, \
                mock.patch("forza_launcher.game.build_plan", side_effect=AssertionError("planned")):
            with self.assertRaises(shader_prebuild.PrebuildError) as cm:
                shader_prebuild.prebuild("cfg", install)
        self.assertEqual(str(cm.exception), "rebuild")
        blocker.assert_called_once_with("cfg", install)


class HelperOutput(unittest.TestCase):
    def test_the_builds_python_tools_write_utf8(self):
        with mock.patch.object(builder.cleanenv, "clean_environment", return_value={"PATH": "x"}):
            self.assertEqual(builder.script_environment(), {"PATH": "x", "PYTHONIOENCODING": "utf-8"})

    def test_the_title_update_and_native_helpers_get_it(self):
        import inspect
        for fn in (builder.apply_title_update, builder.stage_runtime_update, builder.stage_native_menu_update):
            with self.subTest(fn=fn.__name__):
                self.assertIn("script_environment()", inspect.getsource(fn))

    def test_the_local_server_writes_utf8_on_windows_only(self):
        with mock.patch.object(cli, "utf8_stdio") as utf8, mock.patch.object(cli, "run_live_server"):
            cli.main(["--live-server", "server.py"])
        self.assertEqual(utf8.called, sys.platform == "win32")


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
            root=p, reason=datafolder.portable_reason(), chars="ñ ú é", why=datafolder.reason_words("ñ ú é"),
            fix=datafolder.own_folder_fix(plain=True)))
        self.assertIn("ñ ú é. Such a path needs Windows 10 version 1903 or newer, and this PC runs an older Windows "
                      "(build 17763). To use another folder, ", last)
        prepare.take_build_lock.assert_not_called()
        datafolder.portable_problem.assert_not_called()
        self.assertFalse(p.parent.exists())          # nothing made: no P, no downloads folder

    def test_linux_and_plain_paths_are_unchanged(self):
        """No Windows, or a plain path on Windows: check_folder, the build and --prepare see nothing new."""
        p = self.t / NANDU
        # The test is about path characters: the free space of this PC's temporary folder must not matter.
        enough = mock.patch("forza_launcher.build_env.free_disk", return_value=500 * datafolder.GB)
        enough.start()
        self.addCleanup(enough.stop)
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


    def test_dry_run_changes_its_streams_on_windows_only(self):
        """--dry-run prints the data folder's path: into a pipe in the Windows code page a Cyrillic folder ended it
        with an encoding error."""
        from forza_launcher import game
        home = Path(self.tmp.name)      # --dry-run reads this copy's launcher.json, and may save it
        for platform, calls in (("win32", 1), ("linux", 0)):
            with self.subTest(platform=platform), redirect_stdout(io.StringIO()) as out, \
                    mock.patch.object(paths, "config_dir", return_value=home / "config"), \
                    mock.patch.object(paths, "standard_data_home", return_value=home / "data"), \
                    mock.patch.object(sys, "platform", platform), mock.patch.object(cli, "utf8_stdio") as utf8, \
                    mock.patch.object(game, "find_game", return_value=(None, ["\u0418\u0433\u0440\u044b"])):
                self.assertEqual(cli.dry_run(), 1)
            self.assertEqual(utf8.call_count, calls)
            self.assertTrue(out.getvalue().strip())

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
            why=datafolder.reason_words("ñ ú é"), fix=datafolder.own_folder_fix(plain=True)))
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

    def test_play_looks_for_the_game_only_after_its_busy_checks(self):
        """Play while a task runs says so and stops: the game is not looked for (its exe is read only later)."""
        from forza_launcher import game
        self.setup.cfg.advanced["data_root"] = str(self.t / "plain data")
        shown = []
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch.object(self.win, "carry_failure_cleared", return_value=True), \
                mock.patch.object(self.win.catalogs, "busy", return_value=True), \
                mock.patch.object(game, "find_game", side_effect=AssertionError("looked for the game")) as find, \
                mock.patch.object(self.win.play, "show_message", lambda text, err=False: shown.append(text)):
            self.win.start_game()
        find.assert_not_called()
        self.assertEqual(len(shown), 1)
        self.assertIn("catalog operation", shown[0])

    def test_play_asks_for_the_rebuild_of_an_older_game_before_the_other_checks(self):
        from types import SimpleNamespace
        from forza_launcher import builder as b, game
        self.setup.cfg.advanced["data_root"] = str(self.t / "plain data")
        install = SimpleNamespace(dir=self.t / "runtime", exe=self.t / "runtime" / "forza.exe", source="")
        shown = []
        with mock.patch.object(datafolder, "IS_WINDOWS", True), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252), \
                mock.patch.object(self.win, "carry_failure_cleared", return_value=True), \
                mock.patch.object(game, "find_game", return_value=(install, [])), \
                mock.patch.object(datafolder, "play_blocker", return_value="rebuild it") as blocker, \
                mock.patch.object(b, "cpu_blocker", side_effect=AssertionError("went on")), \
                mock.patch.object(self.win.play, "show_message", lambda text, err=False: shown.append(text)):
            self.win.start_game()
        blocker.assert_called_once_with(self.setup.cfg, install)
        self.assertEqual(shown, ["rebuild it"])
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
        paths.reset_portable()
        self.addCleanup(paths.reset_portable)     # window.run caches P from RECOMPLAUNCHER_DATA: not for later tests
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
                why = datafolder.reason_words("ñ ú é")
        finally:
            sys.excepthook, __import__("threading").excepthook = hooks
        probe.assert_not_called()                           # (the probe would write P/config)
        self.assertFalse(p.exists())
        self.assertEqual(len(shown), 1)
        self.assertIn("ñ ú é", shown[0])
        self.assertEqual(why, datafolder.WINDOWS_TOO_OLD.format(build=OLD_WINDOWS) + " ")
        self.assertIn(f"cannot read on this PC: ñ ú é. {why}To use another folder, ", shown[0])   # why, then the way out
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


@unittest.skipUnless(sys.platform == "win32", "the real Windows registry and version, junctions, pipes and exes")
class OnWindows(unittest.TestCase):
    """This PC as it is (the CI job: Windows Server 2022, build 20348, code page 1252): such folders are allowed
    here, and a child launcher through a pipe agrees with the rule read in this process."""

    def setUp(self):
        for x in (mock.patch.object(datafolder, "windows_build", REAL_WINDOWS_BUILD),
                  mock.patch.object(datafolder, "wine_version", REAL_WINE_VERSION)):
            x.start()
            self.addCleanup(x.stop)
        self.code_page = datafolder.system_code_page()
        self.reach = datafolder.utf8_reach()
        print(f"\nsystem code page (registry ACP): {self.code_page}, Windows build {datafolder.windows_build()}, "
              f"Wine {datafolder.wine_version()!r}: {self.reach}", file=sys.stderr)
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

    def test_the_version_is_read(self):
        build = datafolder.windows_build()
        self.assertIsInstance(build, int)
        self.assertGreaterEqual(build, 7600)                   # Windows 7 or newer: a real build number
        self.assertIsNone(datafolder.wine_version())           # (the CI job runs on Windows itself)
        self.assertEqual(sys.getwindowsversion().platform_version[2], build)

    def test_prepare_through_a_pipe_follows_the_rule(self):
        for name in (NANDU, CYRILLIC):
            with self.subTest(name=name):
                data = Path(self.tmp.name) / name / "datos"
                data.parent.mkdir()
                r = subprocess.run([sys.executable, str(HERE / "main.py"), "--prepare"], cwd=str(HERE),
                                   capture_output=True, timeout=120, env=self.env(data))
                out = r.stdout.decode("utf-8")            # strict: anything else than UTF-8 fails here
                last = out.splitlines()[-1]
                if self.reach[0]:                         # Windows 10 1903 and newer, or a UTF-8 code page
                    self.assertEqual(r.returncode, prepare.EXIT_WRONG_INPUT,
                                     out + r.stderr.decode("utf-8", "replace"))
                    self.assertEqual(last, prepare.NO_GAME)
                    self.assertIn(str(data), out)
                    continue
                self.assertEqual(r.returncode, prepare.EXIT_FOLDER, out + r.stderr.decode("utf-8", "replace"))
                self.assertTrue(last.startswith(f"The data folder {data} ("), last)
                self.assertIn("cannot read on this PC: " + " ".join(dict.fromkeys(c for c in name if ord(c) > 127)),
                              last)
                self.assertFalse(data.exists())

    def test_a_junction_with_a_plain_name_is_seen_as_such_a_folder(self):
        import _winapi
        real = Path(self.tmp.name) / NANDU
        real.mkdir()
        link = Path(self.tmp.name) / "plain-junction"
        _winapi.CreateJunction(str(real), str(link))
        self.assertEqual(datafolder.non_ascii_chars(link), "ñ ú é")
        self.assertEqual(datafolder.unbuildable_chars(link), "" if self.reach[0] else "ñ ú é")
        with mock.patch.object(datafolder, "windows_build", return_value=OLD_WINDOWS), \
                mock.patch.object(datafolder, "system_code_page", return_value=1252):
            self.assertEqual(datafolder.unbuildable_chars(link), "ñ ú é")      # an older Windows: refused

    def test_a_real_exe_manifest_is_read(self):
        """python.exe has a manifest (Windows 10 supportedOS, long paths) without the UTF-8 code page."""
        from forza_launcher import pe_manifest
        self.assertIs(pe_manifest.utf8_code_page(sys.executable), False)
        self.assertTrue(pe_manifest.process_manifests(sys.executable))

    def test_a_bundled_tool_prints_utf8_through_a_pipe(self):
        script = Path(self.tmp.name) / "hello.py"
        script.write_text('print("Привет p-ñandú été")\n', encoding="utf-8")
        r = subprocess.run([sys.executable, str(HERE / "main.py"), "--run-script", str(script)], cwd=str(HERE),
                           capture_output=True, timeout=120, env=self.env(Path(self.tmp.name) / "P"))
        self.assertEqual(r.stdout.decode("utf-8").strip(), "Привет p-ñandú été")

    def test_a_tool_run_from_source_prints_utf8_through_a_pipe(self):
        """A launcher run from source starts a plain Python for the Title Update 4 and native helpers: its
        environment makes its output UTF-8 (a code page 1252 pipe stopped on Cyrillic, #1040)."""
        lines = []

        class Rep(builder.Reporter):
            def log(self, text):
                lines.append(text)
        code = "print('Привет p-ñandú été')"
        builder.run([sys.executable, "-c", code], self.tmp.name, builder.script_environment(), Rep())
        self.assertIn("Привет p-ñandú été", lines)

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
