"""The one data folder (portable mode, #786; RecompLauncher, #1012): python3 -m unittest launcher/test_portable_paths.py

--data DIR, else RECOMPLAUNCHER_DATA, else portable.txt or a recompdata folder next to the launcher; none of
them set: the usual folders, exactly as before. The first group of tests runs today's code twice, once as it
is and once with the path functions that this change touched (paths.config_dir and data_home, Config's
__init__, save and data_home, game._portable) put back as they were before it, kept below, and compares every
path and Play's launch plan; the launch plan's --user_data_root rule, which both runs share, is checked on its
own. It does not run main's code itself: that comparison was made outside the tests."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401
from forza_launcher import builder, cli, config, datafolder, game, linux_update, paths, saves, updater  # noqa: E402
from forza_launcher.config import Config  # noqa: E402


# ---- the rule before the data folder of its own, kept as it was (paths.py and config.py) -------------------

def before_config_dir() -> Path:
    if paths.IS_WINDOWS:
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "ForzaReImagined"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "forza-reimagined"


def before_data_home() -> Path:
    if paths.IS_WINDOWS:
        return datafolder.windows_default()
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "forza"


def before_cfg_data_home(self) -> Path:
    override = self.advanced.get("data_root", "").strip()
    return Path(override) if override else before_data_home()


def before_init(self, path=None, root=None):
    self.path = path or before_config_dir() / "launcher.json"
    self.root = None
    self.d = config._default()
    self.loaded = False
    self.gamertag_cleaned = None
    self.notices = []
    self.load()


def before_save(self):
    config._atomic_write(self.path, json.dumps(self.d, indent=2) + "\n")


def before_rule():
    """The launcher as it was: its path functions in place of today's."""
    return [mock.patch.object(paths, "config_dir", before_config_dir),
            mock.patch.object(paths, "data_home", before_data_home),
            mock.patch.object(Config, "data_home", before_cfg_data_home),
            mock.patch.object(Config, "__init__", before_init),
            mock.patch.object(Config, "save", before_save),
            mock.patch.object(game, "_portable", lambda cfg: False)]


class Setting:
    """A temporary home for one system: its environment, IS_WINDOWS, and no data folder of its own."""

    def __init__(self, windows: bool, chosen: bool = False, legacy: bool = False, saved: bool = True):
        self.windows, self.chosen, self.legacy, self.saved = windows, chosen, legacy, saved
        self.base = None    # the same folder for both runs of before_and_now: the paths can be compared

    def __enter__(self):
        if self.base is None:
            self.tmp = tempfile.TemporaryDirectory()
            self.base = Path(self.tmp.name)
        t = self.base / "w"
        shutil.rmtree(t, ignore_errors=True)
        t.mkdir()
        self.work = t
        home = t / "home"
        env = {"HOME": str(home), "PATH": os.environ.get("PATH", "")}
        if self.windows:
            env.update(APPDATA=str(home / "AppData" / "Roaming"), LOCALAPPDATA=str(home / "AppData" / "Local"),
                       USERPROFILE=str(home))
        self.patches = [mock.patch.dict(os.environ, env, clear=True),
                        mock.patch.object(paths, "IS_WINDOWS", self.windows),
                        mock.patch.object(datafolder, "IS_WINDOWS", self.windows),
                        mock.patch.object(paths, "app_dir", lambda: t / "launcher"),
                        # (on a real Windows PC the known Documents folder, not the player's own one)
                        mock.patch.object(datafolder, "game_default_data_home",
                                          lambda: (home / "Documents" / "forza") if self.windows
                                          else home / ".local" / "share" / "forza"),
                        mock.patch("pathlib.Path.home", lambda: home)]
        for p in self.patches:
            p.start()
        paths.reset_portable()
        if self.legacy:
            (home / "Documents" / "forza" / "game").mkdir(parents=True)
            (home / "Documents" / "forza" / "game" / "default.xex").write_bytes(b"x")
        if self.saved:
            saved = {"settings": {"frame_rate": 30}, "online": {"mode": "offline"},
                     "tu_package": str(t / "TU" / "tu4"), "dlc_dir": str(t / "DLC")}
            if self.chosen:
                saved["advanced"] = {"data_root": str(t / "My Games" / "Forza data")}
            before_config_dir().mkdir(parents=True, exist_ok=True)
            (before_config_dir() / "launcher.json").write_text(json.dumps(saved), encoding="utf-8")
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()
        paths.reset_portable()
        shutil.rmtree(self.work, ignore_errors=True)

    def cleanup(self):
        if self.base is not None:
            self.tmp.cleanup()
            self.base = None


def everything(work: Path) -> dict:
    """Every path the launcher uses, Play's launch plan (preview and real), forza.toml and launcher.json."""
    cfg = Config()
    out = {"config_dir": paths.config_dir(), "launcher_log": paths.launcher_log(), "data_home": paths.data_home(),
           "default_game_files": paths.default_game_files(), "cfg.path": cfg.path, "cfg.loaded": cfg.loaded,
           "cfg.data_home": cfg.data_home(), "cfg.game_files": cfg.game_files(),
           "runtime": builder.runtime_dir(cfg.data_home()), "downloads": updater.downloads_dir(),
           "update_result": linux_update.result_path(), "suggested": datafolder.suggested_folder(),
           "identity": datafolder.game_default_data_home(), "cfg.d": json.dumps(cfg.d, sort_keys=True)}
    p = saves.profile_for(cfg)
    out["saves"] = (p.home, p.root, p.key, p.backups)
    rt = builder.runtime_dir(cfg.data_home())
    rt.mkdir(parents=True, exist_ok=True)
    (rt / game.EXE).write_bytes(b"")
    install, looked = game.find_game(cfg)
    out["find_game"] = (install.dir, looked)
    for write in (False, True):
        plan = game.build_plan(cfg, install, write=write, log=lambda _t: None)
        out[f"plan{write}"] = (plan.argv, plan.env, plan.unset, plan.cwd, plan.toml_path, plan.toml_text, plan.notes,
                               plan.server_argv)
        out[f"user_data_root{write}"] = [a for a in plan.argv if str(a).startswith("--user_data_root")]
    out["forza.toml"] = (install.dir / "forza.toml").read_text(encoding="utf-8")
    cfg.save()
    out["launcher.json"] = cfg.path.read_bytes()
    out["files"] = sorted(str(f.relative_to(work)) for f in work.rglob("*") if f.is_file())
    return {k: str(v) for k, v in out.items()}


def before_and_now(setting: Setting):
    try:
        with setting as s:
            now = everything(s.work)
        with setting as s:
            patches = before_rule()
            for p in patches:
                p.start()
            try:
                before = everything(s.work)
            finally:
                for p in reversed(patches):
                    p.stop()
    finally:
        setting.cleanup()
    return before, now


SETTINGS = {
    "Linux": dict(windows=False), "Linux, a folder chosen in Settings": dict(windows=False, chosen=True),
    "Linux, first start": dict(windows=False, saved=False),
    "Windows": dict(windows=True), "Windows, a folder chosen in Settings": dict(windows=True, chosen=True),
    "Windows, a v0.1.x install in Documents": dict(windows=True, legacy=True),
    "Windows, first start": dict(windows=True, saved=False),
}


class NothingSetIsUnchanged(unittest.TestCase):
    """No --data, no RECOMPLAUNCHER_DATA, no portable.txt, no recompdata: the same paths, forza.toml, launch
    plan, launcher.json and files as before, on Windows and on Linux (the tar.gz, the Flatpak, the Deck)."""

    def test_every_path_and_the_launch_plan_are_the_same(self):
        for name, kw in SETTINGS.items():
            with self.subTest(name):
                before, now = before_and_now(Setting(**kw))
                self.assertEqual(now, before)
                # the launch plan's line both runs share (game.py): --user_data_root only for a folder the
                # player chose, and always on Windows (the game's own default there is Documents\forza)
                named = kw.get("chosen") or kw["windows"]
                for write in (False, True):
                    self.assertEqual(now[f"user_data_root{write}"] != "[]", bool(named))

    def test_the_comparison_sees_a_data_folder_of_its_own(self):
        # not a comparison that passes whatever happens: with RECOMPLAUNCHER_DATA the plan differs
        setting = Setting(windows=False)
        try:
            with setting as s:
                with mock.patch.dict(os.environ, {paths.DATA_ENV: str(s.work / "P")}):
                    paths.reset_portable()
                    now = everything(s.work)
        finally:
            setting.cleanup()
        before, _ = before_and_now(Setting(windows=False))
        self.assertNotEqual(now["planTrue"], before["planTrue"])
        self.assertIn("--user_data_root=", now["planTrue"])

    def test_nothing_set_means_no_data_folder_of_its_own(self):
        for windows in (False, True):
            setting = Setting(windows=windows)
            with setting:
                self.assertIsNone(paths.portable_root())
                self.assertEqual(paths.portable_source(), "")
                self.assertEqual(paths.relaunch_args(), [])
                self.assertFalse(Config().portable())
            setting.cleanup()


class Rule(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name)
        self.app = self.t / "launcher"
        self.app.mkdir()
        paths.reset_portable()

    def tearDown(self):
        paths.reset_portable()
        self.tmp.cleanup()

    def find(self, data_arg=None, env=None):
        return paths.find_portable_root(data_arg, env or {}, self.app)

    def test_each_source_and_the_order(self):
        self.assertIsNone(self.find())
        (self.app / "recompdata").mkdir()
        self.assertEqual(self.find(), (self.app / "recompdata", "recompdata"))
        (self.app / "portable.txt").write_text("x")
        self.assertEqual(self.find(), (self.app / "recompdata", "portable.txt"))
        env = {"RECOMPLAUNCHER_DATA": str(self.t / "rl")}
        self.assertEqual(self.find(env=env), (self.t / "rl", "RECOMPLAUNCHER_DATA"))
        self.assertEqual(self.find(self.t / "arg", env), (self.t / "arg", "--data"))

    def test_portable_txt_alone(self):
        (self.app / "portable.txt").write_text("x")
        self.assertEqual(self.find(), (self.app / "recompdata", "portable.txt"))

    def test_a_recompdata_file_is_not_the_folder(self):
        (self.app / "recompdata").write_text("x")
        self.assertIsNone(self.find())

    def test_relative_or_empty_environment_is_ignored(self):
        for value in ("", "   ", "relative/folder", "recompdata"):
            with self.subTest(value=value):
                self.assertIsNone(self.find(env={"RECOMPLAUNCHER_DATA": value}))

    def test_data_argument_gets_a_subfolder_in_somebody_elses_folder(self):
        empty = self.t / "empty"
        empty.mkdir()
        self.assertEqual(paths.data_arg_folder(empty), empty)
        self.assertEqual(paths.data_arg_folder(self.t / "new"), self.t / "new")      # does not exist yet
        busy = self.t / "Games"
        (busy / "photos").mkdir(parents=True)
        self.assertEqual(paths.data_arg_folder(busy), busy / "ForzaReImagined")
        ours = self.t / "ours"
        (ours / "config").mkdir(parents=True)
        (ours / "config" / "launcher.json").write_text("{}")     # this copy's own, before it built anything
        (ours / "B13EBABEBABEBABE").mkdir()
        self.assertEqual(paths.data_arg_folder(ours), ours)
        started = self.t / "started"
        (started / "config").mkdir(parents=True)
        (started / "config" / "carry-over.json").write_text("{}")   # a first start cut short
        self.assertEqual(paths.data_arg_folder(started), started)
        built = self.t / "built"
        (built / "runtime").mkdir(parents=True)
        self.assertEqual(paths.data_arg_folder(built), built)
        self.assertEqual(paths.data_arg_folder("rel", cwd=str(self.t)), self.t / "rel")

    def test_a_folder_holding_only_what_the_launcher_made_is_ours(self):
        """A failed `--data P --build` (build.lock), a first start that stopped early (the carry-over's lock, the
        launcher log) or an empty config folder: the next --data P is P again, as RECOMPLAUNCHER_DATA=P is."""
        for name, files in (("build_lock", [builder.BUILD_LOCK]),
                            ("carry_lock", [os.path.join("config", datafolder.CARRY_LOCK)]),
                            ("launcher_log", [os.path.join("config", "launcher.log")]),
                            ("carry_state", [os.path.join("config", datafolder.CARRY_MARK)])):
            with self.subTest(name=name):
                p = self.t / name
                for f in files:
                    (p / f).parent.mkdir(parents=True, exist_ok=True)
                    (p / f).write_bytes(b"")
                self.assertEqual(paths.data_arg_folder(p), p)
        for name, folders in (("empty_config", ["config"]), ("empty_config_tree", ["config/a/b"])):
            with self.subTest(name=name):
                p = self.t / name
                for d in folders:
                    (p / d).mkdir(parents=True)
                self.assertEqual(paths.data_arg_folder(p), p)
        mixed = self.t / "mixed"                       # an empty config next to a player's (empty) folder: theirs
        for d in ("config", "photos"):
            (mixed / d).mkdir(parents=True)
        self.assertEqual(paths.data_arg_folder(mixed), mixed / "ForzaReImagined")
        theirs = self.t / "theirs"                     # a player's own config folder with a file in it: theirs
        (theirs / "config").mkdir(parents=True)
        (theirs / "config" / "settings.ini").write_text("x")
        self.assertEqual(paths.data_arg_folder(theirs), theirs / "ForzaReImagined")
        deep = self.t / "deep"                         # a file deep down in a config folder: theirs
        (deep / "config" / "b").mkdir(parents=True)
        (deep / "config" / "b" / "f").write_text("x")
        self.assertEqual(paths.data_arg_folder(deep), deep / "ForzaReImagined")

    def test_own_markers_name_the_launchers_own_files(self):
        for name in (builder.BUILD_LOCK, os.path.join("config", datafolder.CARRY_LOCK),
                     os.path.join("config", datafolder.CARRY_MARK), os.path.join("config", "launcher.log")):
            self.assertIn(name, paths.OWN_MARKERS)
        self.assertNotIn("config", paths.OWN_MARKERS)
        with mock.patch.object(paths, "portable_root", return_value=self.t / "P"):
            self.assertEqual(paths.launcher_log(), self.t / "P" / "config" / "launcher.log")

    def test_split_data_arg(self):
        self.assertEqual(paths.split_data_arg([]), ([], None))
        self.assertEqual(paths.split_data_arg(["--data", "/x", "--dry-run"]), (["--dry-run"], "/x"))
        self.assertEqual(paths.split_data_arg(["--build", "--data=/y", "--jobs", "2"]), (["--build", "--jobs", "2"], "/y"))
        self.assertEqual(paths.split_data_arg(["--data-dir", "/z"]), (["--data-dir", "/z"], None))
        for bad in (["--data"], ["--data="], ["--data", ""], ["--data", "--build"], ["--data=-x"]):
            with self.assertRaises(ValueError):
                paths.split_data_arg(bad)
        self.assertEqual(paths.split_data_arg(["--data", "./-x"]), ([], "./-x"))

    def test_shortcut_args(self):
        p = self.t / "P"
        for env, arg, expected in (({}, None, []),
                                   ({"RECOMPLAUNCHER_DATA": str(p)}, None, ["--data", str(p)]),
                                   ({}, str(p), ["--data", str(p)])):
            with self.subTest(env=env, arg=arg), mock.patch.dict(os.environ, env):
                paths.reset_portable()
                if arg:
                    paths.set_data_arg(arg)
                self.assertEqual(paths.shortcut_args(), expected)
        (self.app / "portable.txt").write_text("x")      # found from anywhere: nothing to pass
        with mock.patch.object(paths, "app_dir", lambda: self.app):
            paths.reset_portable()
            self.assertEqual(paths.portable_source(), "portable.txt")
            self.assertEqual(paths.shortcut_args(), [])

    def test_the_folders_follow_the_data_folder(self):
        p = self.t / "P"
        with mock.patch.dict(os.environ, {"RECOMPLAUNCHER_DATA": str(p)}):
            paths.reset_portable()
            self.assertEqual(paths.portable_root(), p)
            self.assertEqual(paths.config_dir(), p / "config")
            self.assertEqual(paths.launcher_log(), p / "config" / "launcher.log")
            self.assertEqual(paths.data_home(), p)
            self.assertEqual(paths.default_game_files(), p / "game")
            self.assertEqual(updater.downloads_dir(), p / "config" / "updates")
            self.assertNotEqual(paths.standard_config_dir(), p / "config")
            self.assertNotEqual(paths.standard_data_home(), p)
            cfg = Config()
            self.assertTrue(cfg.portable())
            self.assertEqual(cfg.path, p / "config" / "launcher.json")
            cfg.advanced["data_root"] = str(self.t / "elsewhere")      # does not apply to a folder of its own
            self.assertEqual(cfg.data_home(), p)
            self.assertEqual(cfg.game_files(), p / "game")
            self.assertEqual(paths.relaunch_args(), [])

    def test_data_argument_wins_and_is_passed_to_a_restart(self):
        p = self.t / "P"
        with mock.patch.dict(os.environ, {"RECOMPLAUNCHER_DATA": str(self.t / "other")}):
            paths.set_data_arg(str(p))
            self.assertEqual((paths.portable_root(), paths.portable_source()), (p, "--data"))
            self.assertEqual(paths.relaunch_args(), ["--data", str(p)])

    def test_cli_takes_data_out_for_every_mode(self):
        p = self.t / "P"
        seen = {}
        with mock.patch.object(cli, "dry_run", lambda: seen.setdefault("root", paths.portable_root()) and 0):
            self.assertEqual(cli.main(["--data", str(p), "--dry-run"]), 0)
        self.assertEqual(seen["root"], p)
        with mock.patch("sys.stderr"), mock.patch.object(cli, "utf8_stdio") as utf8:
            self.assertEqual(cli.main(["--data"]), 2)
        utf8.assert_called_once_with()          # the error names a folder: printed in UTF-8
        with mock.patch.object(cli, "utf8_stdio") as utf8, mock.patch.object(cli, "dry_run", return_value=0):
            cli.main(["--dry-run"])
        utf8.assert_not_called()                # the other modes keep their streams as before

    def test_cli_leaves_the_arguments_of_a_script_alone(self):
        with mock.patch.object(cli, "run_live_server") as run:
            cli.main(["--run-script", "tool.py", "--data", "/x"])
        run.assert_called_once_with(["tool.py", "--data", "/x"])
        self.assertIsNone(paths.portable_root())


class RelativePaths(unittest.TestCase):
    """launcher.json's paths inside the data folder are saved relative to it, so the folder can move."""

    def test_round_trip_and_moved_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            p = t / "P"
            cfg = Config(p / "config" / "launcher.json", root=p)
            cfg["tu_package"] = str(p / "title-update" / "tu4")
            cfg["game_root"] = str(p / "game")
            cfg["dlc_dir"] = str(t / "outside" / "DLC")                 # outside: stays absolute
            cfg.profile["xenia_content"] = ""
            cfg.advanced["blocked_root"] = str(p)
            cfg.save()
            saved = json.loads((p / "config" / "launcher.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["tu_package"], os.path.join("title-update", "tu4"))
            self.assertEqual(saved["game_root"], "game")
            self.assertEqual(saved["dlc_dir"], str(t / "outside" / "DLC"))
            self.assertEqual(saved["advanced"]["blocked_root"], ".")
            self.assertEqual(saved["profile"]["xenia_content"], "")
            self.assertEqual(cfg["tu_package"], str(p / "title-update" / "tu4"))   # in memory: absolute
            again = Config(p / "config" / "launcher.json", root=p)
            self.assertEqual(again["tu_package"], str(p / "title-update" / "tu4"))
            self.assertEqual(again.advanced["blocked_root"], str(p))
            os.rename(p, t / "moved")
            moved = Config(t / "moved" / "config" / "launcher.json", root=t / "moved")
            self.assertEqual(moved["tu_package"], str(t / "moved" / "title-update" / "tu4"))
            self.assertEqual(moved["game_root"], str(t / "moved" / "game"))
            self.assertEqual(moved.game_files(), t / "moved" / "game")
            self.assertEqual(moved["dlc_dir"], str(t / "outside" / "DLC"))

    def test_without_a_folder_of_its_own_nothing_is_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "launcher.json").write_text(json.dumps({"tu_package": "relative/tu4", "game_root": str(t / "g")}))
            cfg = Config(t / "launcher.json")
            self.assertFalse(cfg.portable())
            self.assertEqual(cfg["tu_package"], "relative/tu4")
            cfg.save()
            self.assertEqual((t / "launcher.json").read_text(encoding="utf-8"), json.dumps(cfg.d, indent=2) + "\n")


if __name__ == "__main__":
    unittest.main()
