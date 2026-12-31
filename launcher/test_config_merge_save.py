"""Two launchers on one data folder (#1062): a window that stays open never writes a setting it did not change
over a newer value another launcher (--prepare, a second window) saved meanwhile.
python3 -m unittest launcher/test_config_merge_save.py"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import config as config_mod   # noqa: E402
from forza_launcher.config import Config           # noqa: E402


class TwoLaunchers(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.p = Path(self._tmp.name) / "P"
        self.path = self.p / "config" / "launcher.json"
        Config(self.path, root=self.p).save()           # the folder's settings as a first start leaves them

    def tearDown(self):
        self._tmp.cleanup()

    def open(self):
        return Config(self.path, root=self.p)

    def disk(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def prepare_names_the_title_update(self):
        """What `launcher --prepare` does at its step 8: its own Config, tu_package set, saved."""
        tu = self.p / "title-update" / "TU4.zip"
        prep = self.open()
        prep["tu_package"] = str(tu)
        prep["game_root"] = ""
        prep.save()
        return tu

    # --- the report ---
    def test_closing_a_window_keeps_what_prepare_wrote(self):
        window = self.open()
        tu = self.prepare_names_the_title_update()
        self.assertEqual(self.disk()["tu_package"], os.path.join("title-update", "TU4.zip"))
        window.save()                                    # closing the window (Settings flush)
        self.assertEqual(self.disk()["tu_package"], os.path.join("title-update", "TU4.zip"))
        self.assertEqual(window["tu_package"], str(tu))  # the window knows it now too
        self.assertEqual(Config(self.path, root=self.p)["tu_package"], str(tu))

    def test_a_window_change_after_prepare_keeps_both(self):
        window = self.open()
        self.prepare_names_the_title_update()
        window.settings["frame_rate"] = 30
        window.save()
        on_disk = self.disk()
        self.assertEqual(on_disk["tu_package"], os.path.join("title-update", "TU4.zip"))
        self.assertEqual(on_disk["settings"]["frame_rate"], 30)
        window.save()                                    # a second save of the window: still nothing undone
        self.assertEqual(self.disk()["tu_package"], os.path.join("title-update", "TU4.zip"))

    # --- one window alone: as before ---
    def test_one_window_saves_as_before(self):
        window = self.open()
        window.settings["frame_rate"] = 30
        window["dlc_dir"] = str(self.p / "dlc")
        window.save()
        expected = json.dumps(config_mod.relative_paths(window.d, self.p), indent=2) + "\n"
        self.assertEqual(self.path.read_text(encoding="utf-8"), expected)
        window.settings["frame_rate"] = 60
        window.save()
        self.assertEqual(self.disk()["settings"]["frame_rate"], 60)
        self.assertEqual(self.disk()["dlc_dir"], "dlc")

    def test_one_window_still_writes_when_nothing_changed(self):
        # the save writes the whole file as before (a hand-made gap is filled, the format is the launcher's)
        window = self.open()
        before = self.path.stat().st_mtime_ns
        os.utime(self.path, ns=(before - 10**9, before - 10**9))
        window.save()
        self.assertNotEqual(self.path.stat().st_mtime_ns, before - 10**9)

    # --- two windows ---
    def test_different_keys_both_survive(self):
        a, b = self.open(), self.open()
        a.settings["frame_rate"] = 30
        b.online["mode"] = "offline"
        b.save()
        a.save()
        on_disk = self.disk()
        self.assertEqual(on_disk["settings"]["frame_rate"], 30)
        self.assertEqual(on_disk["online"]["mode"], "offline")
        self.assertEqual(a.online["mode"], "offline")
        b.save()                                         # and b, which has not seen a's change, keeps it too
        on_disk = self.disk()
        self.assertEqual(on_disk["settings"]["frame_rate"], 30)
        self.assertEqual(on_disk["online"]["mode"], "offline")

    def test_same_key_the_last_save_wins(self):
        # (A row the in-game Graphics screen also has, as Frame rate, goes by its file's order of changes, #1092:
        # test_ingame_record's two-window tests.)
        a, b = self.open(), self.open()
        a.settings["window_width"] = 1280
        b.settings["window_width"] = 1920
        b.save()
        a.save()
        self.assertEqual(self.disk()["settings"]["window_width"], 1280)
        b.settings["window_width"] = 2560
        b.save()
        self.assertEqual(self.disk()["settings"]["window_width"], 2560)

    def test_what_the_window_saved_alone_is_no_longer_its_change(self):
        """The window saves at every change, so its saved values are the file's: another launcher that changes one
        of them afterwards is the newer one, and the window's next save (its close) keeps that."""
        window = self.open()
        window.settings["frame_rate"] = 30
        window["tu_package"] = str(self.p / "title-update" / "old.zip")
        window.save()                                    # alone: the whole file
        other = self.open()
        other.settings["frame_rate"] = 120
        other.save()
        tu = self.prepare_names_the_title_update()       # --prepare names its own copy over the window's pick
        window.save()                                    # the window closes
        on_disk = self.disk()
        self.assertEqual(on_disk["settings"]["frame_rate"], 120)
        self.assertEqual(on_disk["tu_package"], os.path.join("title-update", "TU4.zip"))
        self.assertEqual(window.settings["frame_rate"], 120)
        self.assertEqual(window["tu_package"], str(tu))

    def test_a_key_the_window_saved_then_deletes_stays_deleted(self):
        window = self.open()
        window.d["custom_radio"]["stations"]["slot1"] = {"name": "Mine"}
        window.save()                                    # alone: the whole file, the station in it
        other = self.open()
        other.settings["frame_rate"] = 120
        other.save()                                     # another launcher writes the file (the station kept)
        del window.d["custom_radio"]["stations"]["slot1"]
        window.save()
        self.assertEqual(self.disk()["custom_radio"]["stations"], {})
        self.assertEqual(self.disk()["settings"]["frame_rate"], 120)

    def test_a_list_is_one_value(self):
        a, b = self.open(), self.open()
        a.d["mods"] = {"order": ["one"], "disabled": []}
        b.d["mods"] = {"order": ["two", "three"], "disabled": ["two"]}
        b.d["online"]["added_servers"] = ["example.org:1"]
        b.save()
        a.save()
        on_disk = self.disk()
        self.assertEqual(on_disk["mods"], {"order": ["one"], "disabled": ["two"]})  # each changed its own key
        self.assertEqual(on_disk["online"]["added_servers"], ["example.org:1"])

    def test_a_key_the_other_launcher_removed_stays_removed(self):
        a, b = self.open(), self.open()
        b.d["custom_radio"]["stations"] = {"slot1": {"name": "Mine"}}
        b.save()
        a2 = self.open()                                 # a window opened after that one
        b.d["custom_radio"]["stations"] = {}
        b.save()
        a2.settings["frame_rate"] = 30
        a2.save()
        self.assertEqual(self.disk()["custom_radio"]["stations"], {})
        self.assertEqual(a2.d["custom_radio"]["stations"], {})
        a.save()
        self.assertEqual(self.disk()["custom_radio"]["stations"], {})

    def test_a_required_key_removed_by_hand_stays_in_memory(self):
        window = self.open()
        d = self.disk()
        del d["settings"]["frame_rate"]
        d["tu_package"] = "x.zip"
        self.path.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
        window.save()
        self.assertNotIn("frame_rate", self.disk()["settings"])   # not this window's change: left as it is
        self.assertIn("frame_rate", window.settings)               # the launcher still has a value
        self.assertEqual(self.disk()["tu_package"], "x.zip")

    def test_a_file_made_by_another_launcher_after_the_window_opened(self):
        self.path.unlink()
        window = self.open()                             # no file yet: today's defaults
        self.prepare_names_the_title_update()
        window.save()
        self.assertEqual(self.disk()["tu_package"], os.path.join("title-update", "TU4.zip"))

    # --- what the window changed at load is not its own change ---
    def test_a_setting_migrated_at_load_is_not_this_windows_change(self):
        # an older launcher's file: "Sleep while waiting for the GPU" saved off, not migrated yet (#640)
        d = self.disk()
        d["migrated"]["gpu_wait_blocking"] = False
        d["settings"]["gpu_wait_blocking"] = False
        self.path.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
        a = self.open()
        self.assertIs(a.settings["gpu_wait_blocking"], True)   # migrated on
        b = self.open()
        b.settings["gpu_wait_blocking"] = False                 # the player turns it off in another window
        b.save()
        a.save()
        self.assertIs(self.disk()["settings"]["gpu_wait_blocking"], False)
        self.assertIs(self.disk()["migrated"]["gpu_wait_blocking"], True)
        self.assertIs(a.settings["gpu_wait_blocking"], False)

    def test_a_default_filled_at_load_is_not_this_windows_change(self):
        # an older or hand-made file without tu_package: the window fills today's default ("") at load
        d = self.disk()
        del d["tu_package"]
        self.path.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
        window = self.open()
        self.assertEqual(window["tu_package"], "")
        self.prepare_names_the_title_update()
        window.save()
        self.assertEqual(self.disk()["tu_package"], os.path.join("title-update", "TU4.zip"))

    def test_a_key_the_window_keeps_from_the_defaults_is_not_written_back_later(self):
        window = self.open()
        window.settings["frame_rate"] = 30
        window.save()
        d = self.disk()
        del d["settings"]["frame_rate"]                         # an older launcher writes the file without it
        d["tu_package"] = "x.zip"
        self.path.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
        window.save()
        self.assertEqual(window.settings["frame_rate"], 30)    # kept in memory, as the launcher reads it
        d["tu_package"] = "y.zip"                               # and writes it again, still without it
        self.path.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
        window.save()
        self.assertNotIn("frame_rate", self.disk()["settings"])  # not the window's change: not written back
        self.assertEqual(self.disk()["tu_package"], "y.zip")

    def test_prepare_game_root_and_a_window_that_chose_one_meanwhile(self):
        # --prepare sets game_root "" (step 10); when it already was "", that is not its change, and a game
        # folder the player chose in a window while the build ran is kept: the later change wins
        prep = self.open()
        window = self.open()
        window["game_root"] = str(self.p / "my-game")
        window.save()
        prep["tu_package"] = str(self.p / "title-update" / "TU4.zip")
        prep["game_root"] = ""
        prep.save()
        self.assertEqual(self.disk()["game_root"], "my-game")
        self.assertEqual(self.disk()["tu_package"], os.path.join("title-update", "TU4.zip"))

    # --- the file on disk at save time ---
    def test_a_read_failing_for_an_instant_is_tried_again(self):
        # Windows: reading the file fails (sharing violation) while another launcher replaces it; that is not a
        # missing file, which would be written whole over --prepare's settings
        window = self.open()
        self.prepare_names_the_title_update()
        window.settings["frame_rate"] = 30
        real, fails = Path.read_bytes, [PermissionError(13, "sharing violation")] * 2

        def read_bytes(path):
            if path == self.path and fails:
                raise fails.pop()
            return real(path)
        with mock.patch.object(config_mod, "_RETRIES", 3), mock.patch.object(config_mod, "_RETRY_DELAY", 0), \
                mock.patch.object(Path, "read_bytes", autospec=True, side_effect=read_bytes):
            window.save()
        self.assertEqual(fails, [])
        on_disk = self.disk()
        self.assertEqual(on_disk["tu_package"], os.path.join("title-update", "TU4.zip"))
        self.assertEqual(on_disk["settings"]["frame_rate"], 30)

    def test_a_file_that_stays_unreadable_is_written_whole_as_before(self):
        window = self.open()
        window.settings["frame_rate"] = 30
        real = Path.read_bytes

        def read_bytes(path):
            if path == self.path:
                raise PermissionError(13, "denied")
            return real(path)
        with mock.patch.object(config_mod, "_RETRIES", 2), mock.patch.object(config_mod, "_RETRY_DELAY", 0), \
                mock.patch.object(Path, "read_bytes", autospec=True, side_effect=read_bytes) as rb:
            window.save()
        self.assertEqual(len([c for c in rb.call_args_list if c.args[0] == self.path]), 3)
        self.assertEqual(self.disk(), json.loads(json.dumps(config_mod.relative_paths(window.d, self.p))))

    def test_a_replace_failing_for_an_instant_is_tried_again(self):
        # Windows: os.replace fails while another launcher has launcher.json open to read it
        window = self.open()
        window.settings["frame_rate"] = 30
        real, fails = os.replace, [PermissionError(13, "access denied")]

        def replace(src, dst):
            if fails:
                raise fails.pop()
            return real(src, dst)
        with mock.patch.object(config_mod, "_RETRIES", 3), mock.patch.object(config_mod, "_RETRY_DELAY", 0), \
                mock.patch.object(config_mod.os, "replace", side_effect=replace):
            window.save()
        self.assertEqual(self.disk()["settings"]["frame_rate"], 30)
        self.assertEqual(sorted(x.name for x in self.path.parent.iterdir()), ["launcher.json"])

    def test_a_replace_that_keeps_failing_raises_and_leaves_no_temp_file(self):
        window = self.open()
        window.settings["frame_rate"] = 30
        before = self.path.read_bytes()
        with mock.patch.object(config_mod, "_RETRIES", 2), mock.patch.object(config_mod, "_RETRY_DELAY", 0), \
                mock.patch.object(config_mod.os, "replace", side_effect=PermissionError(13, "denied")) as rep:
            with self.assertRaises(PermissionError):
                window.save()
        # launcher.json's three tries (the in-game graphics file is written before it, #1092, and fails alike)
        self.assertEqual(sum(1 for c in rep.call_args_list if Path(c.args[1]) == self.path), 3)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(sorted(x.name for x in self.path.parent.iterdir()), ["launcher.json"])

    def test_file_missing_at_save_is_written_whole(self):
        window = self.open()
        window.settings["frame_rate"] = 30
        self.path.unlink()
        window.save()
        self.assertEqual(self.disk(), json.loads(json.dumps(config_mod.relative_paths(window.d, self.p))))

    def test_file_corrupted_at_save_is_written_whole(self):
        window = self.open()
        window.settings["frame_rate"] = 30
        for bad in (b"{not json", b"[1, 2]", b"\xff\xfe\x00"):
            self.path.write_bytes(bad)
            window.save()
            self.assertEqual(self.disk(), json.loads(json.dumps(config_mod.relative_paths(window.d, self.p))))

    def test_file_corrupted_when_loaded_then_written_by_another(self):
        self.path.write_bytes(b"{not json")
        window = self.open()                             # today's defaults
        self.prepare_names_the_title_update()            # --prepare could not read it either, and wrote its own
        window.settings["frame_rate"] = 30
        window.save()
        on_disk = self.disk()
        self.assertEqual(on_disk["tu_package"], os.path.join("title-update", "TU4.zip"))
        self.assertEqual(on_disk["settings"]["frame_rate"], 30)

    def test_no_write_when_the_window_has_nothing_to_add(self):
        window = self.open()
        self.prepare_names_the_title_update()
        text = self.path.read_text(encoding="utf-8")
        with mock.patch.object(config_mod, "_atomic_write") as write:
            window.save()
        write.assert_not_called()
        self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_a_failed_write_keeps_the_window_change_for_the_next_save(self):
        window = self.open()
        self.prepare_names_the_title_update()
        window.settings["frame_rate"] = 30
        with mock.patch.object(config_mod, "_atomic_write", side_effect=OSError(28, "No space left")):
            with self.assertRaises(OSError):
                window.save()
        window.save()
        on_disk = self.disk()
        self.assertEqual(on_disk["settings"]["frame_rate"], 30)
        self.assertEqual(on_disk["tu_package"], os.path.join("title-update", "TU4.zip"))

    def test_usual_folders_without_a_data_folder_of_its_own(self):
        path = Path(self._tmp.name) / "usual" / "launcher.json"
        with mock.patch.object(config_mod.paths, "standard_data_home", return_value=Path(self._tmp.name) / "data"):
            Config(path).save()
            window, other = Config(path), Config(path)
            other["tu_package"] = "/games/TU4.zip"
            other.save()
            window.settings["frame_rate"] = 30
            window.save()
        on_disk = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["tu_package"], "/games/TU4.zip")
        self.assertEqual(on_disk["settings"]["frame_rate"], 30)


class OtherSettings(unittest.TestCase):
    def test_a_number_the_game_cannot_read_is_refused(self):
        # one integer over 64 bits and the game starts without any setting of forza.toml (#1049)
        for text in ('profile_xuid = 0xE030000004B490FA', 'a = 9223372036854775808', 'a = -9223372036854775809',
                     'a = [1, {b = 0xFFFFFFFFFFFFFFFF}]', '[t]\nb = 0xFFFFFFFFFFFFFFFF'):
            with self.subTest(text):
                self.assertIn('too big', config_mod.validate_extras(text))
                self.assertNotIn('Not valid TOML', config_mod.validate_extras(text))
        # named as the player wrote it: a profile_xuid line under [profile] would be another setting
        for text, name in (('profile_xuid = 0xE030000004B490FA', 'profile_xuid'),
                           ('[profile]\nxuid = 0xE030000004B490FA', '[profile] xuid'),
                           ('profile_xuid = "1"\n[profile]\nxuid = 0xE030000004B490FA', '[profile] xuid')):
            says = config_mod.validate_extras(text)
            self.assertTrue(says.startswith(name+' = 0xE030000004B490FA is a number too big'), says)
            self.assertTrue(says.endswith('in quotes there: "E030000004B490FA"'), says)
        self.assertTrue(config_mod.validate_extras('[a.b]\nc = 0xFFFFFFFFFFFFFFFF').startswith('[a.b] c has'))
        for text in ('a = 0xE030000004B490FA', 'profile_xuid = -9223372036854775809', 'profile_xuid = 0x1E030000004B490FA'):
            self.assertNotIn('quotes', config_mod.validate_extras(text))
        self.assertIn('Not valid TOML yet', config_mod.validate_extras('a = '))
        for text in ('', 'profile_xuid = "E030000004B490FA"', 'a = 9223372036854775807\nb = -9223372036854775808',
                     'a = 1e300\nb = true\nc = [0x7FFFFFFFFFFFFFFF]'):
            with self.subTest(text):
                self.assertIsNone(config_mod.validate_extras(text))


    def test_a_name_given_both_ways_counts_as_in_the_sdk(self):
        # it applies the tables in the order of their names, so profile_xuid comes after [profile]
        for text in ('profile_xuid = "A"\n[profile]\nxuid = "B"', 'profile.xuid = "B"\nprofile_xuid = "A"'):
            self.assertEqual(config_mod.flatten(config_mod.parse_toml(text)), {'profile_xuid': 'A'})

    def test_a_start_with_one_saved_earlier_says_so(self):
        from forza_launcher import game
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = Config(root / "launcher.json")
            cfg.advanced["data_root"] = str(root / "home")
            cfg.online["mode"] = "offline"
            install = game.GameInstall(root / "rt", root / "rt" / game.EXE)
            for text, says in (("profile_xuid = 0xE030000004B490FA", True), ('profile_xuid = "E030000004B490FA"', False)):
                cfg.advanced["extras_toml"] = text
                notes = game.build_plan(cfg, install, write=False, log=lambda _t: None).notes
                self.assertEqual(any("ignores every setting of forza.toml" in n for n in notes), says, notes)


class Merge3(unittest.TestCase):
    def test_rules(self):
        m = config_mod._merge3
        self.assertEqual(m({"a": 1}, {"a": 1}, {"a": 2}), {"a": 2})        # theirs
        self.assertEqual(m({"a": 1}, {"a": 3}, {"a": 1}), {"a": 3})        # mine
        self.assertEqual(m({"a": 1}, {"a": 3}, {"a": 2}), {"a": 3})        # both: this save, the last, wins
        self.assertEqual(m({"a": 1, "b": 1}, {"a": 1, "b": 1}, {"b": 1}), {"b": 1})   # removed by them
        self.assertEqual(m({"a": 1}, {}, {"a": 2}), {})                    # removed here: the last save wins
        self.assertEqual(m({}, {"n": 1}, {"t": 2}), {"n": 1, "t": 2})      # added on both sides
        self.assertIs(type(m({"a": False}, {"a": 0}, {"a": False})["a"]), int)   # a type change is a change
        self.assertIs(type(m({"a": 1}, {"a": 1.0}, {"a": 1})["a"]), float)
        self.assertEqual(m({"a": [1]}, {"a": [1, 2]}, {"a": [3]}), {"a": [1, 2]})


if __name__ == "__main__":
    unittest.main()
