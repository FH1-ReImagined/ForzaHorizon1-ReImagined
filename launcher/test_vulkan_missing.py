"""Windows can't load vulkan-1.dll (#1282): the launcher says so and offers Direct3D 12 instead of a game that just
closes. Run: python3 -m unittest launcher/test_vulkan_missing.py"""
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolated_home  # noqa: E402,F401

from forza_launcher import build_env, game, gpu, paths, shader_prebuild, vulkan_probe  # noqa: E402
from forza_launcher.config import Config  # noqa: E402

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

MISSING = json.dumps({"error": "LoaderMissing: Could not find module 'vulkan-1.dll'", "loader": False})
RTX = {"name": "NVIDIA GeForce RTX 3060 Ti", "vendor_id": 0x10DE, "device_id": 0x2486, "type": 2,
       "api": "1.4.303", "driver": 0}
HD520 = {"name": "Intel(R) HD Graphics 520", "vendor_id": 0x8086, "device_id": 0x1916, "type": 1,
         "api": "1.2.203", "driver": 0x19453A}
# The log of the report
LOG = """[2026-12-30 23:00:33.307] [info] [core] [t19960] ANSI code page: 65001 (UTF-8)
[2026-12-30 23:00:33.307] [error] [core] [t19960] Failed to load vulkan-1.dll
[2026-12-30 23:00:33.307] [error] [gpu] [t19960] Unable to create graphics provider
[2026-12-30 23:00:33.308] [error] [core] [t19960] Graphics presentation setup failed: C0000001
"""


class Base(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(gpu, "IS_WINDOWS", True), mock.patch.object(gpu, "_vk_missing", False),
                  mock.patch.object(gpu, "_vk_devices", []),
                  mock.patch.dict(os.environ, {"FORZA_VULKAN_DEVICES": ""})):
            p.start()
            self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def config(self, vendor=gpu.NVIDIA, **settings):
        path = self.root / "launcher.json"
        # A data folder of its own each time: the in-game graphics file there is read and written too (#1092)
        data = tempfile.mkdtemp(dir=self.root)
        path.write_text(json.dumps({"settings": {"gpu_backend": "vulkan", **settings}, "advanced": {"data_root": data}}))
        cfg = Config(path)
        cfg.gpu.update(vendor=vendor, checked=True, name="NVIDIA GeForce RTX 3060 Ti" if vendor == gpu.NVIDIA else "")
        cfg.d["check_updates"] = False
        return cfg


class Probe(Base):
    def answer(self, text):
        def run(args, timeout=12):
            Path(args[-1]).write_text(text)
            return ""
        return mock.patch.object(gpu, "_run", side_effect=run)

    def test_the_probe_tells_a_missing_loader_from_other_failures(self):
        out = self.root / "d.json"
        with mock.patch.object(vulkan_probe, "_loader", side_effect=FileNotFoundError("vulkan-1.dll")):
            self.assertEqual(vulkan_probe.main([str(out)]), 0)
        self.assertTrue(gpu.vulkan_loader_missing(out.read_text()))
        loader = mock.MagicMock()
        loader.vkCreateInstance.return_value = -9   # the loader is there, no driver answers
        with mock.patch.object(vulkan_probe, "_loader", return_value=loader):
            vulkan_probe.main([str(out)])
        self.assertIn("vkCreateInstance returned -9", out.read_text())
        self.assertFalse(gpu.vulkan_loader_missing(out.read_text()))

    def test_only_a_clear_answer_counts(self):
        for text in ("", "{", "[]", json.dumps({"devices": []}), json.dumps({"error": "OSError: x"}),
                     json.dumps({"devices": [RTX]})):
            self.assertFalse(gpu.vulkan_loader_missing(text), text)
        self.assertFalse(gpu.vulkan_missing())          # not asked yet
        with mock.patch.object(gpu, "_run", side_effect=OSError):
            self.assertIsNone(gpu.vulkan_devices())
        self.assertFalse(gpu.vulkan_missing())          # the probe itself failed

    def test_missing_then_back_after_a_recheck(self):
        with self.answer(MISSING):
            self.assertIsNone(gpu.vulkan_devices())
        self.assertTrue(gpu.vulkan_missing())
        with self.answer(json.dumps({"devices": [RTX]})):
            self.assertIsNone(gpu.vulkan_devices())     # asked once per session
            self.assertTrue(gpu.vulkan_missing())
            self.assertEqual(gpu.recheck_vulkan(), [RTX])
        self.assertFalse(gpu.vulkan_missing())

    def test_windows_only(self):
        gpu.set_vulkan_missing(True)
        with mock.patch.object(gpu, "IS_WINDOWS", False):
            self.assertFalse(gpu.vulkan_missing())

    def test_override(self):
        with mock.patch.dict(os.environ, {"FORZA_VULKAN_DEVICES": MISSING}):
            self.assertIsNone(gpu.vulkan_devices())
        self.assertTrue(gpu.vulkan_missing())


class Fix(Base):
    def setUp(self):
        super().setUp()
        gpu.set_vulkan_missing(True)

    def test_vulkan_is_warned_about_and_direct3d_12_is_not(self):
        cfg = self.config()
        self.assertEqual(cfg.vulkan_warning(), gpu.VULKAN_MISSING_TEXT)
        self.assertEqual(cfg.use_vulkan_fix(), {"gpu_backend": "d3d12"})
        self.assertEqual((cfg.vulkan_warning(), cfg.vulkan_fix()), ("", {}))
        self.assertFalse(cfg.gpu["d3d12_for_driver"])   # not the Intel driver's Direct3D 12: no offer follows

    def test_no_warning_while_vulkan_loads(self):
        gpu.set_vulkan_missing(False)
        cfg = self.config()
        self.assertEqual((cfg.vulkan_warning(), cfg.vulkan_fix()), ("", {}))

    def test_everything_that_starts_on_vulkan_goes_off(self):
        for settings, fix in (({"present_effect": "fsr3"}, {"present_effect": "fsr"}),
                              ({"fh1_upscaler": "quality"}, {"fh1_upscaler": "off"}),
                              ({"forza_antialiasing": "dlaa"}, {"forza_antialiasing": "game"}),
                              ({"forza_antialiasing": "fsr3_native"}, {"forza_antialiasing": "game"}),
                              ({"forza_antialiasing": "smaa"}, {"forza_antialiasing": "game"})):
            cfg = self.config(**settings)
            self.assertEqual(cfg.use_vulkan_fix(), {"gpu_backend": "d3d12", **fix})
            self.assertFalse(cfg.starts_on_vulkan(), settings)

    def test_direct3d_12_with_fsr_3_still_starts_on_vulkan(self):
        cfg = self.config(gpu_backend="d3d12", present_effect="fsr3")
        self.assertTrue(cfg.vulkan_warning())
        self.assertEqual(cfg.use_vulkan_fix(), {"present_effect": "fsr"})
        self.assertFalse(cfg.vulkan_warning())

    PLACES = (({"extra_args": "--gpu_backend=%s"}, "Extra command-line flags"),
              ({"extra_args": "--fullscreen --gpu_backend %s"}, "Extra command-line flags"),
              ({"extra_env": "REX_GPU_BACKEND=%s"}, "Environment variables"),
              ({"extras_toml": "gpu_backend = '%s'"}, "Other settings"))

    def advanced(self, place, backend, **settings):
        cfg = self.config(**settings)
        cfg.advanced.update({k: v % backend for k, v in place.items()})
        return cfg

    def test_vulkan_of_the_players_own_is_named_and_no_button_offered(self):
        for place, name in self.PLACES:
            for settings in ({}, {"gpu_backend": "d3d12"}, {"fh1_upscaler": "quality"}):
                with self.subTest(place=place, settings=settings):
                    cfg = self.advanced(place, "vulkan", **settings)
                    before = dict(cfg.settings)
                    self.assertIn(name, cfg.vulkan_warning())
                    self.assertEqual((cfg.vulkan_fix(), cfg.use_vulkan_fix()), ({}, {}))
                    self.assertEqual(cfg.settings, before)
                    cfg.advanced.update(dict.fromkeys(place, ""))   # removed, as the text asks
                    if cfg.starts_on_vulkan():
                        self.assertEqual(cfg.vulkan_warning(), gpu.VULKAN_MISSING_TEXT)
                        self.assertTrue(cfg.use_vulkan_fix())
                    self.assertEqual(cfg.vulkan_warning(), "")

    def test_direct3d_12_of_the_players_own_needs_no_warning(self):
        for place, _name in self.PLACES:
            cfg = self.advanced(place, "d3d12")
            self.assertEqual((cfg.vulkan_warning(), cfg.vulkan_fix()), ("", {}), place)

    def test_an_intel_driver_warning_does_not_come_instead(self):
        cfg = self.config(gpu.INTEL)
        cfg.gpu["vulkan"] = [HD520]
        cfg.advanced["extra_args"] = "--gpu_backend=d3d12"
        self.assertEqual((cfg.vulkan_warning(), cfg.vulkan_fix()), ("", {}))

    def test_their_direct3d_12_with_fsr_3(self):
        for place, _name in self.PLACES:
            with self.subTest(place=place):
                cfg = self.advanced(place, "d3d12", present_effect="fsr3")
                self.assertEqual(cfg.vulkan_warning(), gpu.VULKAN_MISSING_TEXT)
                fix = cfg.use_vulkan_fix()
                self.assertEqual(fix["present_effect"], "fsr")
                # never in forza.toml twice, which Play refuses
                self.assertEqual("gpu_backend" in fix, "extras_toml" not in place)
                self.assertEqual(cfg.vulkan_warning(), "")

    def test_the_command_line_outranks_the_environment_and_that_forza_toml(self):
        cfg = self.config()
        cfg.advanced.update(extra_args="--gpu_backend=d3d12", extra_env="REX_GPU_BACKEND=vulkan",
                            extras_toml="gpu_backend = 'vulkan'")
        self.assertFalse(cfg.starts_on_vulkan())
        cfg.advanced["extra_args"] = ""
        self.assertIn("Environment variables", cfg.vulkan_warning())
        cfg.advanced["extra_env"] = "REX_GPU_BACKEND=d3d12"
        self.assertFalse(cfg.starts_on_vulkan())

    @unittest.skipUnless(paths.IS_WINDOWS, "the plan of a Windows start")
    def test_the_answer_is_that_of_the_launch_plan(self):
        """What Play really passes (game.build_plan) starts on the renderer starts_on_vulkan says."""
        install = game.GameInstall(self.root, self.root / "forza.exe", "test")
        for backend in ("vulkan", "d3d12"):
            for chosen in ("vulkan", "d3d12"):
                for place, _name in self.PLACES:
                    if "extras_toml" in place and chosen == "d3d12":
                        continue        # twice in forza.toml: refused
                    with self.subTest(place=place, backend=backend, chosen=chosen):
                        cfg = self.advanced(place, backend, gpu_backend=chosen)
                        plan = game.build_plan(cfg, install, write=False)
                        self.assertEqual(shader_prebuild.uses_vulkan(plan), cfg.starts_on_vulkan())

    def test_fields_the_launcher_cannot_read(self):
        cfg = self.config()
        cfg.advanced.update(extra_args='"--gpu_backend=d3d12', extras_toml="gpu_backend = ")
        self.assertEqual(cfg.vulkan_warning(), gpu.VULKAN_MISSING_TEXT)     # Play names the unreadable field itself

    def test_regpu_counts_as_vulkan_only_without_its_plugin(self):
        cfg = self.config(gpu_backend="regpu")
        install = SimpleNamespace(dir=self.root)
        with mock.patch("forza_launcher.game.find_game", return_value=(install, [])), \
                mock.patch("forza_launcher.regpu.available", return_value=True):
            self.assertEqual(cfg.vulkan_warning(), "")
        with mock.patch("forza_launcher.game.find_game", return_value=(install, [])), \
                mock.patch("forza_launcher.regpu.available", return_value=False):
            self.assertEqual(cfg.use_vulkan_fix(), {"gpu_backend": "d3d12"})

    def test_an_intel_driver_problem_keeps_its_own_record(self):
        cfg = self.config(gpu.INTEL)
        cfg.gpu["vulkan"] = [HD520]
        self.assertEqual(cfg.vulkan_warning(), gpu.VULKAN_MISSING_TEXT)
        self.assertEqual(cfg.use_vulkan_fix(), {"gpu_backend": "d3d12"})
        self.assertTrue(cfg.gpu["d3d12_for_driver"])

    def test_the_prebuild_is_not_recommended(self):
        cfg = self.config()
        with mock.patch.object(shader_prebuild, "status_plan"), \
                mock.patch.object(shader_prebuild, "build_problem", return_value=""), \
                mock.patch.object(shader_prebuild, "status", return_value=("recommended", "x")):
            self.assertEqual(shader_prebuild.card_state(cfg, object()), ("none", ""))
            gpu.set_vulkan_missing(False)
            self.assertEqual(shader_prebuild.card_state(cfg, object()), ("recommended", "x"))


class CrashText(Base):
    def reason(self, log):
        with mock.patch.object(game, "_log_tail", return_value=log.splitlines()), \
                mock.patch.object(game, "log_path_of", return_value=None):
            return game.crash_reason(SimpleNamespace(toml_text="", argv=[]), 1), game.vulkan_load_failed(None)

    def test_the_reports_log_names_the_cause(self):
        text, failed = self.reason(LOG)
        self.assertIn(gpu.VULKAN_MISSING_TEXT, text)
        self.assertIn("C0000001", text)
        self.assertTrue(failed)

    def test_another_stop_does_not(self):
        text, failed = self.reason(LOG.replace("Failed to load vulkan-1.dll", "Something else"))
        self.assertNotIn(gpu.VULKAN_MISSING_TEXT, text)
        self.assertFalse(failed)


@unittest.skipIf(QApplication is None, "needs PySide6")
class Window(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, answers, **settings):
        """A window whose probe gives `answers` in turn (the last one again): None is a missing loader."""
        from forza_launcher.ui.window import MainWindow
        answers = list(answers)
        self.asked = 0

        def ask(timeout=15):
            self.asked += 1
            found = answers.pop(0) if len(answers) > 1 else answers[0]
            gpu.set_vulkan_missing(found is None)
            return found
        install = SimpleNamespace(dir=self.root, exe=self.root / "forza.exe", source="", kind="")
        build_env.forget_tools()
        self.addCleanup(build_env.forget_tools)
        for p in (mock.patch("forza_launcher.paths.config_dir", return_value=self.root),
                  mock.patch.object(build_env, "_detect_tools", return_value=build_env.Tools()),
                  mock.patch.object(gpu, "vulkan_devices", side_effect=ask)):
            p.start()
            self.addCleanup(p.stop)
        cfg = self.config(**settings)
        with mock.patch("forza_launcher.game.find_game", return_value=(None, [])):
            win = MainWindow(cfg)
            self.addCleanup(win.close)
            self.wait(lambda: self.asked == 1 and (not win.play.intel_driver.isHidden() or cfg.gpu.get("vulkan")))
        # What start_game checks before Vulkan is fine here, and the start itself is recorded
        self.plans = []
        for p in (mock.patch("forza_launcher.game.find_game", return_value=(install, [])),
                  mock.patch("forza_launcher.ui.window.datafolder.folder_blocker", return_value=""),
                  mock.patch("forza_launcher.ui.window.datafolder.play_blocker", return_value=""),
                  mock.patch("forza_launcher.ui.window.builder.cpu_blocker", return_value=""),
                  mock.patch("forza_launcher.ui.window.builder.stale_build", return_value=""),
                  mock.patch("forza_launcher.ui.window.vcruntime.play_state", return_value=("", "")),
                  mock.patch("forza_launcher.installer.check_game_folder", return_value=(True, "")),
                  mock.patch("forza_launcher.game.game_version", return_value=""),
                  mock.patch("forza_launcher.ui.window.dlss.menu_runtime_enabled", return_value=False),
                  mock.patch("forza_launcher.ui.window.dlss.enabled", return_value=False),
                  mock.patch.object(win.play, "refresh"),
                  mock.patch("forza_launcher.game.build_plan",
                             side_effect=lambda cfg, *a, **k: self.plans.append(
                                 (cfg.settings.get("gpu_backend", "vulkan"), k["vr"])) or object()),
                  mock.patch.object(win.saves, "before_launch")):
            p.start()
            self.addCleanup(p.stop)
        return win, cfg

    def wait(self, done, seconds=10):
        end = time.monotonic() + seconds
        while not done() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done())

    def play(self, win, choice=None, vr=False):
        with mock.patch.object(win, "_vulkan_missing_choice", return_value=choice) as ask:
            win.start_game(vr)
            self.wait(lambda: win._vulkan_recheck is None)
        return ask

    def test_the_notice_and_its_button(self):
        win, cfg = self.window([None])
        for notice in (win.play.intel_driver, win.setup.intel_driver):
            self.assertEqual(notice.text.text(), gpu.VULKAN_MISSING_TEXT)
            self.assertFalse(notice.use_d3d12.isHidden())
        win.play.intel_driver.use_d3d12.click()
        self.assertEqual(json.loads(cfg.path.read_text())["settings"]["gpu_backend"], "d3d12")
        self.assertTrue(win.play.intel_driver.isHidden() and win.setup.intel_driver.isHidden())

    def test_play_offers_direct3d_12_and_starts_on_it(self):
        win, _cfg = self.window([None])
        self.play(win, "d3d12").assert_called_once_with(gpu.VULKAN_MISSING_TEXT, True)
        self.assertEqual(self.plans, [("d3d12", False)])

    def test_cancel_starts_nothing_and_asks_again_next_time(self):
        win, cfg = self.window([None])
        self.play(win, "").assert_called_once()
        self.play(win, "").assert_called_once()
        self.assertEqual((self.plans, cfg.settings["gpu_backend"]), ([], "vulkan"))

    def test_play_anyway_is_kept_for_this_launcher_run(self):
        win, _cfg = self.window([None])
        self.play(win, "play").assert_called_once()
        self.play(win).assert_not_called()
        self.assertEqual(self.plans, [("vulkan", False)] * 2)

    def test_a_driver_reinstalled_meanwhile_just_starts(self):
        win, _cfg = self.window([None, [RTX]])
        self.play(win).assert_not_called()
        self.assertEqual(self.plans, [("vulkan", False)])
        self.assertTrue(win.play.intel_driver.isHidden())

    def test_a_second_press_while_it_checks_starts_nothing_more(self):
        win, _cfg = self.window([None, [RTX]])
        win.start_game(False)
        win.start_game(False)
        self.wait(lambda: win._vulkan_recheck is None)
        self.assertEqual(self.plans, [("vulkan", False)])

    def test_a_refused_press_does_not_change_the_kind_of_start(self):
        for first in (False, True):
            with self.subTest(vr=first):
                win, _cfg = self.window([None, [RTX]])
                win.start_game(first)
                win.start_game(not first)
                self.wait(lambda: win._vulkan_recheck is None)
                self.assertEqual(self.plans, [("vulkan", first)])

    def test_vulkan_of_the_players_own_is_not_offered_direct3d_12(self):
        win, cfg = self.window([None])
        cfg.advanced["extra_args"] = "--gpu_backend=vulkan"
        win.settings.flush()
        for notice in (win.play.intel_driver, win.setup.intel_driver):
            self.assertIn("Extra command-line flags", notice.text.text())
            self.assertTrue(notice.use_d3d12.isHidden())
        ask = self.play(win, "")
        self.assertIn("Extra command-line flags", ask.call_args[0][0])
        self.assertIs(ask.call_args[0][1], False)
        cfg.advanced["extra_args"] = "--gpu_backend=d3d12"
        win.settings.flush()
        self.assertTrue(win.play.intel_driver.isHidden() and win.setup.intel_driver.isHidden())
        self.play(win).assert_not_called()
        self.assertEqual(len(self.plans), 1)

    def test_closing_while_it_checks_starts_no_game(self):
        win, _cfg = self.window([None, [RTX]])
        win.start_game(False)
        win.close()
        self.wait(lambda: self.asked == 2)
        for _ in range(20):
            self.app.processEvents()
            time.sleep(0.005)
        self.assertEqual(self.plans, [])

    def test_vr_needs_vulkan_so_direct3d_12_is_not_offered(self):
        win, _cfg = self.window([None])
        win.cfg.settings["gpu_backend"] = "d3d12"
        self.play(win, "", vr=True).assert_called_once_with(gpu.VULKAN_MISSING_VR_TEXT, False)
        self.play(win)                                  # the same settings without VR need no Vulkan
        self.assertEqual(self.plans, [("d3d12", False)])

    def test_the_games_own_log_shows_the_notice_when_the_probe_did_not(self):
        win, _cfg = self.window([[RTX]])
        self.assertTrue(win.play.intel_driver.isHidden())
        win._vulkan_play_anyway = True
        win.session = mock.Mock(stop_requested=False, **{"poll.return_value": 1})
        win.session_plan = SimpleNamespace(toml_text="", argv=[], fm4_track="x")   # (x: nothing is sent or shared)
        with mock.patch.object(game, "_log_tail", return_value=LOG.splitlines()), \
                mock.patch.object(game, "log_path_of", return_value=None), \
                mock.patch.object(win.play.challenges, "refresh"), mock.patch.object(win, "_prepare_crash_report"):
            win._poll()
        self.assertIn(gpu.VULKAN_MISSING_TEXT, win.play.warn.text())
        self.assertFalse(win.play.intel_driver.isHidden())
        self.assertFalse(win._vulkan_play_anyway)       # that answer was wrong: Play asks again

    def test_no_question_while_vulkan_loads(self):
        win, _cfg = self.window([[RTX]])
        self.play(win).assert_not_called()
        self.assertEqual((self.asked, len(self.plans)), (1, 1))   # nothing is asked again either


if __name__ == "__main__":
    unittest.main()
