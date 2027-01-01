"""Text settings with any character in them make a forza.toml both the launcher and the game can read (#1248).

Up to #1248 the launcher wrote a text value with json.dumps, which writes an emoji (a character outside the Basic
Multilingual Plane) as a surrogate pair, "\\ud83c\\udfc1". TOML forbids those escapes: Python's tomllib and the
game's reader (toml++) refused the whole file, Play ended in "Unexpected error" and, with the game built, the
launcher did not open at the next start. Run: python3 -m unittest launcher/test_toml_text_values.py"""
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401
from forza_launcher import build_env, config, fh2ffworld, game, schema  # noqa: E402
from forza_launcher.config import (Config, flatten, import_toml, old_launcher_toml, parse_toml, render_toml,  # noqa: E402
                                   scalar_text, toml_value, validate_extras, write_toml)

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

FLAG = "\U0001F3C1"     # 🏁, outside the Basic Multilingual Plane
TEXTS = ["", "plain ASCII room", 'a "quoted" word', "back\\slash", "\\", '\\"', "\\u0041 not an escape",
         "\\ud83c written out", "\x00", "\x01\x02\x1f", "tab\there", "line\nbreak", "\r\n", "\b\f", "\x7f DEL",
         "café", "Ñandú", "Zürich", "東京ラウンジ", "레이싱", "ÅÄÖ", "Ελλάδα", "שלום", "مرحبا", FLAG, FLAG + " x",
         "🏎️💨", "👩‍👩‍👧", "🇨🇱", "e\u0301", "\u0301 leading mark", "\ufeffBOM", "\u2028\u2029", "\u00a0nbsp",
         "\ufffd", "\ufffe", "\uffff", "\U00010000", "\U0010ffff", "\U000e0001", "\ud7ff\ue000", "x" * 300,
         "\ud83c", "\udfc1", "a\ud83cb", "\udfc1\ud83c", "\ud83c\udfc1"]   # the last five: lone surrogates, a pair


def old_toml_value(v, _numbers=config.toml_value):
    """forza.toml's text value as the launcher wrote it up to #1248."""
    if isinstance(v, (bool, int, float)):
        return _numbers(v)
    return json.dumps(str(v))


# The basic-string rules of a strict TOML 1.0 reader, as toml++ (the game's reader, parser.inl) applies them: only
# these escapes, no surrogate as an escape or as a character, no control character but TAB as itself.
_ESCAPE = re.compile(r'\\(?:[btnfr"\\]|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8})')


def strict_basic_string(literal: str) -> str:
    """The text of TOML basic string `literal` ("..." on one line), read as toml++ reads it; ValueError if it
    would refuse it."""
    if len(literal) < 2 or literal[0] != '"' or literal[-1] != '"':
        raise ValueError(f"not a basic string: {literal!r}")
    body, out, i = literal[1:-1], [], 0
    literal.encode("utf-8")          # a surrogate (UnicodeEncodeError is a ValueError) cannot be in a UTF-8 file
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            m = _ESCAPE.match(body, i)
            if not m:
                raise ValueError(f"unknown escape at {i}: {body[i:i + 3]!r}")
            esc = m[0]
            if esc[1] in "uU":
                cp = int(esc[2:], 16)
                if 0xD800 <= cp <= 0xDFFF or cp > 0x10FFFF:
                    raise ValueError(f"escape of a non-scalar value: {esc}")
                out.append(chr(cp))
            else:
                out.append({"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", '"': '"', "\\": "\\"}[esc[1]])
            i = m.end()
            continue
        if ch == '"':
            raise ValueError(f"unescaped quote at {i}")
        if ord(ch) <= 0x08 or 0x0A <= ord(ch) <= 0x1F or ord(ch) == 0x7F:
            raise ValueError(f"unescaped control character U+{ord(ch):04X}")
        out.append(ch)
        i += 1
    return "".join(out)


def read_both(test, line_value: str):
    """The value of `k = <line_value>` as tomllib and as the strict reader read it, which must agree."""
    by_tomllib = tomllib.loads("k = " + line_value)["k"]
    test.assertEqual(strict_basic_string(line_value), by_tomllib)
    return by_tomllib


class Writer(unittest.TestCase):
    """toml_value, the writer of every text value of forza.toml (settings, live_server, the imported keys)."""

    def test_every_text_reads_back_as_written(self):
        for text in TEXTS:
            with self.subTest(text=text):
                self.assertEqual(read_both(self, toml_value(text)), scalar_text(text))

    def test_every_unicode_scalar_value_reads_back(self):
        scalars = [chr(c) for c in range(0x110000) if not 0xD800 <= c <= 0xDFFF]
        for start in range(0, len(scalars), 0x4000):
            chunk = "".join(scalars[start:start + 0x4000])
            with self.subTest(first=f"U+{ord(chunk[0]):04X}"):
                self.assertEqual(read_both(self, toml_value(chunk)), chunk)

    def test_printable_characters_are_written_as_themselves(self):
        for text in ("café", "東京", FLAG, "e\u0301", "\U0010ffff", "\uffff"):
            self.assertEqual(toml_value(text), f'"{text}"')
        self.assertEqual(toml_value('"\\\t\n\x00\x7f'), '"\\"\\\\\\t\\n\\u0000\\u007F"')

    def test_a_lone_surrogate_is_written_as_the_replacement_character(self):
        self.assertEqual(toml_value("a\ud83cb"), '"a\ufffdb"')
        self.assertEqual(toml_value("\udfc1\ud83c"), '"\ufffd\ufffd"')
        self.assertEqual(toml_value("\ud83c\udfc1"), f'"{FLAG}"')    # a pair is the character it stands for

    def test_other_values_are_unchanged(self):
        self.assertEqual([toml_value(v) for v in (True, False, 0, -7, 2**40, 1.5, 0.1234567)],
                         ["true", "false", "0", "-7", "1099511627776", "1.5", "0.123457"])

    def test_the_old_writer_made_a_file_no_reader_takes(self):
        """What the tests above guard against: json.dumps of an emoji."""
        with self.assertRaises(tomllib.TOMLDecodeError):
            tomllib.loads("k = " + old_toml_value(FLAG))
        with self.assertRaises(ValueError):
            strict_basic_string(old_toml_value(FLAG))


class Folder(unittest.TestCase):
    """A launcher.json in a temporary folder; the usual config and data folders are never used."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for p in (patch("forza_launcher.paths.config_dir", return_value=self.root / "config"),
                  patch("forza_launcher.paths.portable_root", return_value=None),
                  patch("forza_launcher.datafolder.game_default_data_home", return_value=self.root / "documents")):
            p.start()
            self.addCleanup(p.stop)

    def config(self, data=None) -> Config:
        """The Config of launcher.json holding `data` (as json.dumps writes it, which the launcher does), or a new
        one."""
        path = self.root / "launcher.json"
        if data is not None:
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        cfg = Config(path)
        cfg.advanced["data_root"] = str(self.root / "data")
        return cfg

    def rendered(self, cfg) -> dict:
        text = render_toml(cfg)
        for line in text.splitlines():
            m = re.fullmatch(r'[A-Za-z0-9_]+ = (".*")', line)
            if m:
                strict_basic_string(m[1])
        return flatten(parse_toml(text))


class Settings(Folder):
    def test_an_emoji_room_reads_back_from_the_settings_file(self):
        cfg = self.config()
        cfg.settings["live_room"] = FLAG + " club"
        self.assertEqual(self.rendered(cfg)["live_room"], FLAG + " club")

    def test_every_text_setting_reads_back(self):
        keys = [s.key for s in schema.S if s.kind == "str"]
        self.assertIn("live_room", keys)
        for key in keys:
            s = schema.BY_KEY[key]
            for text in TEXTS:
                cfg = self.config()
                cfg.settings[key] = text
                with self.subTest(key=key, text=text):
                    flat = self.rendered(cfg)
                    if key in config.LAUNCHER_ONLY:
                        self.assertNotIn(key, flat)
                    else:
                        want = schema.coerce(s, scalar_text(text))
                        self.assertEqual(flat.get(key, s.default), want)

    def test_a_custom_server_reads_back(self):
        cfg = self.config()
        cfg.online.update(mode="custom", custom_server=f"{FLAG}.example:1234")
        self.assertEqual(self.rendered(cfg)["live_server"], f"{FLAG}.example:1234")

    def test_write_toml_writes_utf8_the_game_reads(self):
        cfg = self.config()
        cfg.settings["live_room"] = FLAG
        path = self.root / "game" / "forza.toml"
        text = write_toml(cfg, path)
        self.assertEqual(path.read_bytes(), text.encode("utf-8"))
        self.assertIn(f'live_room = "{FLAG}"'.encode("utf-8"), path.read_bytes())
        self.assertEqual(tomllib.loads(path.read_bytes().decode("utf-8"))["live_room"], FLAG)

    def test_imported_keys_the_launcher_does_not_manage_read_back(self):
        cfg = self.config()
        import_toml(cfg, f'my_own_text = "{FLAG} \\" \\\\ \\u007F"\nlive_room = "{FLAG}"\n')
        self.assertIsNone(validate_extras(cfg.advanced["extras_toml"]))
        flat = self.rendered(cfg)
        self.assertEqual((flat["my_own_text"], flat["live_room"]), (f'{FLAG} " \\ \x7f', FLAG))


class LoneSurrogate(Folder):
    """A launcher.json edited by hand can hold a lone surrogate ("\\ud83c") in a text setting. No UTF-8 file can
    carry it: the launcher writes it as U+FFFD, the replacement character, where a text setting goes to the game
    (forza.toml, the Room of a world and the server address in the environment), and keeps launcher.json as it is."""

    def test_a_text_setting_goes_to_the_game_as_the_replacement_character(self):
        cfg = self.config({"settings": {"live_room": "club \ud83c"},
                           "online": {"mode": "custom", "custom_server": "host\udfc1:1"},
                           "advanced": {"extras_toml": 'my_key = "\ud83c"'}})
        self.assertEqual((cfg.settings["live_room"], cfg.online["custom_server"]), ("club \ud83c", "host\udfc1:1"))
        self.assertEqual(cfg.advanced["extras_toml"], 'my_key = "\ufffd"')   # Other settings goes in as it is
        flat = self.rendered(cfg)
        self.assertEqual((flat["live_room"], flat["live_server"], flat["my_key"]),
                         ("club \ufffd", "host\ufffd:1", "\ufffd"))
        write_toml(cfg, self.root / "game" / "forza.toml")     # a UTF-8 file can hold it

    def test_the_room_of_a_world_is_the_replacement_character_too(self):
        """FORZA_ROOM of a world start (fh2ffworld.world_room), which encoded the Room as UTF-8 and failed."""
        for room in ("club \ud83c", "club \udce9"):
            value = fh2ffworld.world_room(room, "anthem")
            self.assertEqual(value, "club \ufffd+anthem")
            self.assertEqual(spawned_env({"FORZA_ROOM": value})["FORZA_ROOM"], value)

    def test_launcher_json_keeps_the_text_as_it_was(self):
        cfg = self.config({"settings": {"live_room": "\ud83c"}})
        cfg.settings["live_friends_key"] = "F7"
        cfg.save()
        saved = json.loads((self.root / "launcher.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["settings"]["live_room"], saved["settings"]["live_friends_key"]), ("\ud83c", "F7"))

    def test_a_pair_saved_as_escapes_is_the_character(self):
        """json.dumps (launcher.json) writes an emoji as "\\ud83c\\udfc1", which JSON reads as the character."""
        cfg = self.config({"settings": {"live_room": FLAG}})
        self.assertIn('"\\ud83c\\udfc1"', (self.root / "launcher.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg.settings["live_room"], FLAG)


# A Linux file name whose bytes are not UTF-8 (Python holds b"\xe9" as U+DCE9) and a Windows one with half of a UTF-16
# pair: launcher.json must keep both as they are, or the folder is not found again.
LINUX_NAME = os.fsdecode(b"caf\xe9") if os.name != "nt" else "caf\udce9"
WINDOWS_NAME = "half\ud800pair"


def spawned_env(values: dict) -> dict:
    """`values` as a program started with them in its environment sees them (back as text, UTF-8)."""
    import subprocess
    env = {**os.environ, **values}
    code = ("import json, os, sys; sys.stdout.buffer.write(json.dumps({k: os.environ[k] for k in %r}).encode())"
            % sorted(values))
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, check=True).stdout
    return json.loads(out)


class FolderNames(Folder):
    """Paths and the folder names of mods and texture packs stay as launcher.json has them (#1248)."""

    def test_paths_and_folder_names_survive_a_load_and_a_save(self):
        data = {"game_root": str(self.root / LINUX_NAME / "game"), "tu_package": str(self.root / WINDOWS_NAME),
                "advanced": {"data_root": str(self.root / LINUX_NAME)},
                "mods": {"order": [LINUX_NAME, "other", WINDOWS_NAME], "disabled": [LINUX_NAME, WINDOWS_NAME]},
                "texture_packs": {"order": [WINDOWS_NAME, LINUX_NAME], "disabled": [LINUX_NAME]}}
        path = self.root / "launcher.json"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        cfg = Config(path)
        cfg.settings["live_friends_key"] = "F7"      # a change, so the file is written again
        cfg.save()
        for saved in (json.loads(path.read_text(encoding="utf-8")), Config(path).d):
            self.assertEqual((saved["game_root"], saved["tu_package"], saved["advanced"]["data_root"]),
                             (data["game_root"], data["tu_package"], data["advanced"]["data_root"]))
            self.assertEqual((saved["mods"], saved["texture_packs"]), (data["mods"], data["texture_packs"]))

    def test_a_turned_off_mod_stays_off_in_its_place(self):
        from types import SimpleNamespace
        from forza_launcher import mods
        names = [LINUX_NAME, "other", WINDOWS_NAME]
        self.config({"mods": {"order": names, "disabled": [LINUX_NAME, WINDOWS_NAME]}})
        cfg = Config(self.root / "launcher.json")
        cfg.save()
        found = [SimpleNamespace(folder=n, enabled=True) for n in reversed(names)]
        got = mods.ordered(Config(self.root / "launcher.json"), found)
        self.assertEqual([(m.folder, m.enabled) for m in got], [(LINUX_NAME, False), ("other", True),
                                                                 (WINDOWS_NAME, False)])

    @unittest.skipIf(os.name == "nt", "a file name's bytes that are not UTF-8: Linux")
    def test_such_a_folder_is_found_again(self):
        folder = self.root / LINUX_NAME
        folder.mkdir()
        self.config({"advanced": {"data_root": str(folder)}})
        cfg = Config(self.root / "launcher.json")
        cfg.save()
        self.assertTrue(Path(Config(self.root / "launcher.json").advanced["data_root"]).is_dir())


class OlderLauncherFiles(Folder):
    """What a player with an emoji saved before #1248 has: launcher.json with the emoji (readable) and the
    forza.toml the older launcher wrote from it (readable by nothing)."""

    def old_files(self, room=FLAG, extras=""):
        cfg = self.config()
        cfg.settings["live_room"] = room
        if extras:
            cfg.advanced["extras_toml"] = extras
        cfg.save()
        with patch.object(config, "toml_value", old_toml_value):
            old = render_toml(cfg)
        with self.assertRaises(tomllib.TOMLDecodeError):
            parse_toml(old)
        return old

    def test_old_launcher_toml_reads_the_escapes_as_the_character(self):
        self.assertEqual(old_launcher_toml('a = "\\ud83c\\udfc1"\n'), 'a = "\\U0001F3C1"\n')
        self.assertEqual(old_launcher_toml('a = "\\uD83C\\uDFC1 \\udc00"\n'), 'a = "\\U0001F3C1 \\uFFFD"\n')
        # an escaped backslash before "ud83c" is text, not an escape: left as it is
        self.assertEqual(parse_toml(old_launcher_toml('a = "\\\\ud83c \\ud83c\\udfc1"\n'))["a"], f"\\ud83c {FLAG}")
        self.assertEqual(parse_toml(old_launcher_toml('a = "\\\\ud83c\\udfc1"\n'))["a"], "\\ud83c\ufffd")
        for text in ('a = "\\\\ud83c"\n', 'a = "ok"\n', "[broken\n", 'a = "\\ud83c\\udfc1"\n[broken\n'):
            self.assertEqual(old_launcher_toml(text), text)    # readable, or unreadable for another reason

    def test_the_settings_render_a_readable_file_again(self):
        self.old_files()
        cfg = Config(self.root / "launcher.json")
        self.assertTrue(cfg.loaded)
        self.assertEqual(self.rendered(cfg)["live_room"], FLAG)

    def test_write_toml_replaces_the_unreadable_file(self):
        old = self.old_files()
        path = self.root / "game" / "forza.toml"
        path.parent.mkdir()
        path.write_text(old, encoding="utf-8")
        write_toml(Config(self.root / "launcher.json"), path)
        self.assertEqual(parse_toml(path.read_text(encoding="utf-8"))["live_room"], FLAG)

    def test_a_first_start_imports_the_old_file(self):
        """No launcher.json (a new data folder, or one removed): the older launcher's forza.toml is imported."""
        old = self.old_files(extras=f'my_own_text = "{FLAG}"')
        (self.root / "launcher.json").unlink()
        cfg = self.config()
        self.assertFalse(cfg.loaded)
        import_toml(cfg, old)
        self.assertEqual(cfg.settings["live_room"], FLAG)
        self.assertEqual(self.rendered(cfg)["my_own_text"], FLAG)

    def test_an_old_import_kept_in_other_settings_is_read_again(self):
        """The older launcher's import wrote keys it does not manage into Other settings with the same escapes."""
        self.config({"advanced": {"extras_toml": 'my_own_text = "\\ud83c\\udfc1"'}})
        cfg = Config(self.root / "launcher.json")
        self.assertIsNone(validate_extras(cfg.advanced["extras_toml"]))
        self.assertEqual(self.rendered(cfg)["my_own_text"], FLAG)

    def test_a_literal_string_next_to_an_old_escape_stays_as_written(self):
        """In a literal string ('...', \'\'\'...\'\'\') and a comment a backslash is plain text."""
        text = ('a = \'C:\\udead\'\nb = "\\ud83c\\udfc1"\nc = \'\'\'x\\ud83c\\udfc1\'\'\'\n# "\\ud83c" \'\\udead\'\n'
                'd = """two\\ud83c\\udfc1\nlines \\" \\ud83c"""\n')
        fixed = old_launcher_toml(text)
        self.assertEqual(parse_toml(fixed), {"a": "C:\\udead", "b": FLAG, "c": "x\\ud83c\\udfc1",
                                             "d": f"two{FLAG}\nlines \" \ufffd"})
        self.assertEqual(fixed.splitlines()[3], '# "\\ud83c" \'\\udead\'')

    def test_other_settings_the_player_wrote_stay_as_written(self):
        for extras in ('my_key = "\\\\ud83c"', "my_key = 'C:\\udc00'", "[broken"):
            self.config({"advanced": {"extras_toml": extras}})
            self.assertEqual(Config(self.root / "launcher.json").advanced["extras_toml"], extras)


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class Window(Folder):
    """The real window on the offscreen platform, with the game folder of a built game."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        folder = self.root / "game"
        folder.mkdir()
        (folder / game.EXE).write_bytes(b"")
        self.install = game.GameInstall(folder, folder / game.EXE)
        build_env.forget_tools()
        self.addCleanup(build_env.forget_tools)
        for p in (patch("forza_launcher.game.find_game", return_value=(self.install, [])),
                  patch.object(build_env, "_detect_tools", return_value=build_env.Tools()),
                  patch("urllib.request.urlopen", side_effect=OSError("no network in tests"))):
            p.start()
            self.addCleanup(p.stop)

    def open_window(self, cfg):
        from forza_launcher.ui.window import MainWindow
        cfg.gpu["checked"] = True
        cfg.d["check_updates"] = False
        win = MainWindow(cfg)
        self.addCleanup(win.close)
        self.app.processEvents()
        return win

    def test_a_player_with_an_emoji_room_from_an_older_launcher_opens_it_and_plays(self):
        cfg = self.config()
        cfg.settings["live_room"] = FLAG
        cfg.save()
        with patch.object(config, "toml_value", old_toml_value):
            old = render_toml(cfg)
        toml = self.install.dir / "forza.toml"
        toml.write_text(old, encoding="utf-8")
        cfg = Config(self.root / "launcher.json")
        cfg.advanced["data_root"] = str(self.root / "data")
        self.open_window(cfg)
        self.assertEqual(parse_toml(toml.read_text(encoding="utf-8"))["live_room"], FLAG)   # written at the start
        plan = game.build_plan(cfg, self.install, write=True)
        self.assertEqual(parse_toml(plan.toml_text)["live_room"], FLAG)
        self.assertEqual(parse_toml(toml.read_text(encoding="utf-8"))["live_room"], FLAG)

    def test_a_start_with_a_lone_surrogate_in_room_and_server(self):
        """Play's start: forza.toml readable, and the server address in the environment a program can be started
        with (Linux encodes the environment as UTF-8, where a lone surrogate failed)."""
        cfg = self.config({"settings": {"live_room": "club \ud83c"},
                           "online": {"mode": "custom", "custom_server": "host\ud83c:1"}})
        plan = game.build_plan(cfg, self.install, write=True)
        written = parse_toml((self.install.dir / "forza.toml").read_text(encoding="utf-8"))
        self.assertEqual((written["live_room"], written["live_server"]), ("club \ufffd", "host\ufffd:1"))
        self.assertEqual(plan.env["FORZA_SERVER"], "host\ufffd:1")
        forza = {k: v for k, v in plan.env.items() if k.startswith("FORZA_")}
        self.assertEqual(spawned_env(forza), forza)


if __name__ == "__main__":
    unittest.main()
