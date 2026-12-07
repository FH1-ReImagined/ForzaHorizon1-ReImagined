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
        a, b = self.open(), self.open()
        a.settings["frame_rate"] = 30
        b.settings["frame_rate"] = 120
        b.save()
        a.save()
        self.assertEqual(self.disk()["settings"]["frame_rate"], 30)
        b.settings["frame_rate"] = 144
        b.save()
        self.assertEqual(self.disk()["settings"]["frame_rate"], 144)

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

    # --- the file on disk at save time ---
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


class Merge3(unittest.TestCase):
    def test_rules(self):
        m = config_mod._merge3
        self.assertEqual(m({"a": 1}, {"a": 1}, {"a": 2}), {"a": 2})        # theirs
        self.assertEqual(m({"a": 1}, {"a": 3}, {"a": 1}), {"a": 3})        # mine
        self.assertEqual(m({"a": 1}, {"a": 3}, {"a": 2}), {"a": 3})        # both: this save, the last, wins
        self.assertEqual(m({"a": 1, "b": 1}, {"a": 1, "b": 1}, {"b": 1}), {"b": 1})   # removed by them
        self.assertEqual(m({"a": 1}, {}, {"a": 2}), {})                    # removed here: the last save wins
        self.assertEqual(m({}, {"n": 1}, {"t": 2}), {"n": 1, "t": 2})      # added on both sides
        self.assertEqual(m({"a": False}, {"a": 0}, {"a": False}), {"a": 0})   # a type change is a change
        self.assertEqual(m({"a": [1]}, {"a": [1, 2]}, {"a": [3]}), {"a": [1, 2]})


if __name__ == "__main__":
    unittest.main()
