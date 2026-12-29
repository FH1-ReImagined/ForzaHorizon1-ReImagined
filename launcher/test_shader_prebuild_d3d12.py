"""Prebuild shaders on Direct3D 12 (#1074): when the step is offered (not with ReGPU, not with a game
build whose plugin lacks the Direct3D 12 prebuild exit, nothing to build without a list or stored
pipelines), when it goes stale (render target path, adapter, driver, list, game, cleared driver cache;
never done from Vulkan's leftovers), the run (its Direct3D 12 log lines, its time limits, exit code 1)
and the whole step with a shipped list. No GPU: the game is a stand-in script."""
import importlib
import os
import signal
import struct
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools"))
from forza_launcher import gpu, paths, shader_prebuild as SP  # noqa: E402
import pipeline_list as P  # noqa: E402
from xxh3 import xxh3_64  # noqa: E402

MARK = SP.D3D12_PREBUILD_MARK
DRIVERS = [("Intel(R) UHD Graphics", r"PCI\VEN_8086&DEV_9BC4", "31.0.101.2115"),
           ("NVIDIA GeForce GTX 1650 Ti", r"PCI\VEN_10DE&DEV_1F95", "32.0.15.5597"),
           ("Microsoft Basic Display Adapter", r"ROOT\BasicDisplay", "10.0.26100.1")]


def record(vs, ps=0, salt=0, msaa=0):
    return P.d3d12_record(struct.pack("<QQQQ", vs, 0, ps, 0) +
                          struct.pack("<8I", salt, 0, (msaa & 3) << P.D3D12_MSAA_SHIFT, 0, 0, 0, 0, 0))


def plan_in(tmp, *argv, toml='gpu_backend = "d3d12"\n', plugin=b"MZ" + MARK + b"\0"):
    cwd = Path(tmp) / "game"
    cwd.mkdir(exist_ok=True)
    p = SimpleNamespace(argv=[str(cwd / "forza"), f"--user_data_root={tmp}/ud", f"--log_file={tmp}/forza.log",
                              *argv], cwd=cwd, env={}, unset=[], log_before_start=None, toml_text=toml)
    f = SP.plugin_file(p)
    if plugin is not None and not (f.is_file() and f.read_bytes() == plugin):
        f.write_bytes(plugin)
    return p


def write_store(plan, path, *records):
    d = SP.d3d12_store_dir(plan)
    d.mkdir(parents=True, exist_ok=True)
    (d / P.d3d12_store_name(path)).write_bytes(P.d3d12_header(path) + b"".join(records))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.lists = Path(self.tmp) / "data"
        self.lists.mkdir()
        # No shipped Direct3D 12 list unless a test ships one; this PC's display drivers are fixed.
        patches = [mock.patch.object(paths, "LAUNCHER_ROOT", Path(self.tmp)),
                   mock.patch.object(paths, "PKG_DIR", Path(self.tmp)),
                   mock.patch.object(gpu, "display_driver_entries", side_effect=lambda: list(self.drivers)),
                   mock.patch.object(SP, "d3dscache_root", side_effect=lambda: self.d3dscache)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.drivers = list(DRIVERS)
        self.d3dscache = None

    def sub(self, name):
        d = Path(self.tmp) / name
        d.mkdir()
        return d

    def ship(self, path, *records, mode=None):
        name = path if mode is None else f"{path}.{mode}"
        (self.lists / SP.D3D12_LIST_NAME.format(path=name)).write_bytes(P.d3d12_header(path) + b"".join(records))

    def stamp(self, plan, vendor="intel", pipelines=456):
        path = SP.render_target_path(plan, vendor)
        SP.write_d3d12_stamp(plan, path, vendor, {"pipelines": pipelines, "seconds": 80.4,
                                                  "started": time.time()}, {})


class OfferTests(Base):
    def test_offered_on_direct3d_12_not_on_regpu(self):
        plan = plan_in(self.tmp, "--gpu_vendor=intel")
        write_store(plan, "rov", record(1, 2))
        self.assertEqual(SP.backend(plan), "d3d12")
        state, text = SP.status(plan)
        self.assertEqual(state, "none")
        self.assertIn("1 pipelines your game stored on Direct3D 12 (ROV)", text)
        regpu = plan_in(self.tmp, "--gpu_vendor=intel", toml='gpu_backend = "d3d12"\ngpu_plugin = "regpu"\n')
        self.assertEqual(SP.backend(regpu), "regpu")
        self.assertEqual(SP.status(regpu), ("unavailable", SP.PREBUILD_NOT_REGPU))
        # The command line picks the backend over forza.toml, as in the game.
        self.assertEqual(SP.backend(plan_in(self.tmp, "--gpu_backend=d3d12", toml="")), "d3d12")
        self.assertEqual(SP.backend(plan_in(self.tmp, "--gpu_backend=vulkan")), "vulkan")
        self.assertEqual(SP.status(plan_in(self.tmp, "--gpu_backend=null"))[1], SP.PREBUILD_OTHER_API)

    def test_old_sdk_is_not_offered_and_never_started(self):
        """A plugin without the Direct3D 12 prebuild exit ignores the flag and starts the game."""
        plan = plan_in(self.tmp, "--gpu_vendor=intel", plugin=b"MZ SHADER_PREBUILD: complete, exiting\0")
        write_store(plan, "rov", record(1, 2))
        self.ship("rov", record(3, 4))
        self.assertEqual(SP.status(plan), ("unavailable", SP.D3D12_NOT_IN_BUILD))
        cfg = SimpleNamespace(gpu_vendor=lambda: "intel")
        with mock.patch.object(SP.subprocess, "Popen", side_effect=AssertionError("started")):
            with self.assertRaises(SP.PrebuildError) as cm:
                SP.prebuild_d3d12(cfg, None, plan)
        self.assertEqual(str(cm.exception), SP.D3D12_NOT_IN_BUILD)
        no_plugin = plan_in(self.sub("x"), "--gpu_vendor=intel", plugin=None)
        self.assertEqual(SP.status(no_plugin)[1], SP.D3D12_NOT_IN_BUILD)

    def test_the_mark_across_a_read_boundary(self):
        size = 1 << 20
        blob = b"\0" * (size - 10) + MARK + b"\0" * 100
        plan = plan_in(self.tmp, "--gpu_vendor=intel", plugin=blob)
        self.assertTrue(SP.d3d12_supported(plan))
        SP.plugin_file(plan).write_bytes(blob.replace(MARK, b"x" * len(MARK)))
        os.utime(SP.plugin_file(plan), (1, 1))
        self.assertFalse(SP.d3d12_supported(plan))

    def test_no_shipped_list(self):
        """Without a Direct3D 12 list the step builds the player's own stored pipelines, or is not offered."""
        plan = plan_in(self.tmp, "--gpu_vendor=intel")
        self.assertEqual(SP.status(plan), ("unavailable", SP.D3D12_NOTHING_YET.format(path="ROV")))
        cfg = SimpleNamespace(gpu_vendor=lambda: "intel")
        with mock.patch.object(SP.subprocess, "Popen", side_effect=AssertionError("started")):
            with self.assertRaises(SP.PrebuildError) as cm:
                SP.prebuild_d3d12(cfg, None, plan)
        self.assertEqual(str(cm.exception), SP.D3D12_NOTHING_YET.format(path="ROV"))
        # The other path's store does not count: the game would replay this path's.
        write_store(plan, "rtv", record(1, 2))
        self.assertEqual(SP.status(plan)[0], "unavailable")
        # A ROV-named file with an RTV header is emptied by the game: it does not count either.
        (SP.d3d12_store_dir(plan) / P.d3d12_store_name("rov")).write_bytes(P.d3d12_header("rtv") + record(1, 2))
        self.assertEqual(SP.d3d12_store_records(plan, "rov"), 0)
        self.assertEqual(SP.status(plan)[0], "unavailable")
        write_store(plan, "rov", record(1, 2), record(3, 4))
        self.assertEqual(SP.status(plan)[0], "none")
        # With a shipped list, offered on an empty store too.
        other = plan_in(self.sub("o"), "--gpu_vendor=intel")
        self.ship("rov", record(5, 6))
        state, text = SP.status(other)
        self.assertEqual(state, "none")
        self.assertIn("pipeline list", text)

    def test_nothing_yet_names_the_shader_cache_setting(self):
        """Players who turned the shader cache off store nothing: the text names the setting as the UI does."""
        from forza_launcher import schema
        setting = schema.BY_KEY["store_shaders"]
        self.assertTrue(setting.default)
        self.assertIn(f"Settings > {setting.group} > {setting.label} on (the default)", SP.D3D12_NOTHING_YET)

    def test_render_target_path(self):
        self.assertEqual(SP.render_target_path(plan_in(self.tmp, "--gpu_vendor=intel")), "rov")
        self.assertEqual(SP.render_target_path(plan_in(self.tmp, "--gpu_vendor=nvidia")), "rtv")
        self.assertEqual(SP.render_target_path(plan_in(self.tmp), "intel"), "rov")
        self.assertEqual(SP.render_target_path(plan_in(self.tmp), "amd"), "rtv")
        self.assertIsNone(SP.render_target_path(plan_in(self.tmp)))
        self.assertEqual(SP.status(plan_in(self.tmp)), ("unavailable", SP.D3D12_PATH_UNKNOWN))
        self.assertEqual(SP.render_target_path(plan_in(self.tmp, "--gpu_vendor=intel",
                                                       "--render_target_path_d3d12=rtv")), "rtv")
        toml = 'gpu_backend = "d3d12"\nrender_target_path_d3d12 = "rtv"\n'
        self.assertEqual(SP.render_target_path(plan_in(self.tmp, "--gpu_vendor=intel", toml=toml)), "rtv")
        self.assertEqual(SP.render_target_path(plan_in(self.tmp, "--render_target_path_d3d12=rov", toml=toml)), "rov")

    def test_an_adapter_index_is_not_guessed(self):
        """With d3d12_adapter >= 0 the SDK ignores gpu_vendor and the launcher passes none: a laptop with
        Intel graphics and a GeForce, Settings = Intel and d3d12_adapter = 1 (the GeForce) runs RTV. The
        launcher does not know that adapter's vendor, so it asks for the path instead of guessing ROV."""
        cfg = SimpleNamespace(gpu_vendor=lambda: "intel")
        for plan in (plan_in(self.sub("a"), "--d3d12_adapter=1"),
                     plan_in(self.sub("b"), "--gpu_vendor=intel", "--d3d12_adapter=0"),
                     plan_in(self.sub("c"), toml='gpu_backend = "d3d12"\nd3d12_adapter = 1\n'),
                     plan_in(self.sub("w"), "--d3d12_adapter=-2")):
            write_store(plan, "rov", record(1, 2))
            self.assertIsNone(SP.render_target_path(plan, "intel"))
            self.assertEqual(SP.status(plan, vendor="intel"), ("unavailable", SP.D3D12_PATH_ADAPTER))
            with mock.patch.object(SP.subprocess, "Popen", side_effect=AssertionError("started")):
                with self.assertRaises(SP.PrebuildError) as cm:
                    SP.prebuild_d3d12(cfg, None, plan)
            self.assertEqual(str(cm.exception), SP.D3D12_PATH_ADAPTER)
        self.assertIn("render_target_path_d3d12", SP.D3D12_PATH_ADAPTER)
        # The default (-1) picks by vendor as before; an explicit path works with any adapter.
        self.assertEqual(SP.render_target_path(plan_in(self.tmp, "--d3d12_adapter=-1"), "intel"), "rov")
        self.assertEqual(SP.render_target_path(plan_in(self.tmp, "--d3d12_adapter=1",
                                                       "--render_target_path_d3d12=rtv"), "intel"), "rtv")
        toml = 'gpu_backend = "d3d12"\nd3d12_adapter = 1\nrender_target_path_d3d12 = "rov"\n'
        plan = plan_in(self.sub("t"), toml=toml)
        write_store(plan, "rov", record(1, 2))
        self.assertEqual(SP.status(plan, vendor="nvidia")[0], "none")

    def test_steam_deck_is_amd(self):
        """The Deck's only GPU is AMD's (gpu.DECK_GPU_IDS, PCI vendor 0x1002): RTV, AMD's drivers."""
        self.assertEqual(gpu.PCI_VENDOR[0x1002], gpu.AMD)
        plan = plan_in(self.tmp)
        self.assertEqual(SP.render_target_path(plan, gpu.DECK), "rtv")
        write_store(plan, "rtv", record(1, 2))
        self.assertEqual(SP.status(plan, vendor=gpu.DECK)[0], "none")
        self.drivers = [("AMD Custom GPU 0405", r"PCI\VEN_1002&DEV_163F", "31.0.21001.45002")] + DRIVERS
        self.assertEqual(SP.d3d12_identity(plan, "rtv", gpu.DECK)["drivers"],
                         ["AMD Custom GPU 0405|pci\\ven_1002&dev_163f|31.0.21001.45002"])

    def test_offered_to_players_moved_to_direct3d_12(self):
        """A new launcher.json on a Windows PC whose Intel Vulkan driver is on the legacy branch gets
        Direct3D 12 (#1065); its Setup card then offers the Direct3D 12 prebuild (ROV, Intel)."""
        from forza_launcher import config, game, schema
        with mock.patch.object(paths, "IS_WINDOWS", True):
            importlib.reload(schema)
        self.addCleanup(importlib.reload, schema)
        t = Path(self.tmp)
        cfg = config.Config(t / "launcher.json")
        cfg.advanced["data_root"] = str(t / "home")
        cfg.online["mode"] = "offline"
        cfg.gpu["vendor"] = "intel"
        uhd620 = {"name": "Intel(R) UHD Graphics 620", "vendor_id": 0x8086, "device_id": 0x3EA0, "type": 1,
                  "api": "1.3.215", "driver": 0x194857}
        with mock.patch.object(gpu, "IS_WINDOWS", True):
            cfg.detect_vulkan([uhd620])
        self.assertEqual(cfg.settings["gpu_backend"], "d3d12")
        (t / "rt").mkdir()
        install = game.GameInstall(t / "rt", t / "rt" / game.EXE)
        plan = game.build_plan(cfg, install, write=False, log=lambda _t: None)
        SP.plugin_file(plan).write_bytes(MARK)
        self.ship("rov", record(1, 2))
        self.assertEqual(SP.backend(plan), "d3d12")
        self.assertEqual(SP.render_target_path(plan, cfg.gpu_vendor()), "rov")
        self.assertEqual(SP.status(plan, vendor=cfg.gpu_vendor())[0], "none")
        # The launcher chose Direct3D 12 there: "Recommended" until the first prebuild (#725)
        with mock.patch.object(gpu, "IS_WINDOWS", True):
            self.assertTrue(cfg.d3d12_for_intel_driver())
            state, text = SP.status(plan, vendor=cfg.gpu_vendor(), recommend_first=cfg.d3d12_for_intel_driver())
        self.assertEqual(state, "recommended")
        self.assertTrue(text.startswith(SP.D3D12_INTEL_FIRST), text)

    def test_recommended_before_the_first_prebuild_only_when_asked(self):
        """recommend_first (the Direct3D 12 the launcher chose for the Intel Vulkan driver) turns 'none' into
        'recommended' with the measured reason; a done, stale or unavailable step and Vulkan are unchanged."""
        plan = plan_in(self.tmp, "--gpu_vendor=intel")
        write_store(plan, "rov", record(1, 2))
        none_state, none_text = SP.status(plan, vendor="intel")
        self.assertEqual(none_state, "none")
        self.assertEqual(SP.status(plan, vendor="intel", recommend_first=True),
                         ("recommended", f"{SP.D3D12_INTEL_FIRST} {none_text}"))
        self.assertEqual(SP.D3D12_INTEL_FIRST, (
            "Direct3D 12 is set on this PC's Intel graphics. On our 10th generation Intel UHD test laptop, "
            "with Intel's driver 31.0.101.2141, the benchmark race did not start in 2 of 6 starts from an empty shader "
            "cache without the prebuild, and started in all 6 with it."))     # what was measured (#725), nothing more
        empty = plan_in(self.sub("empty"), "--gpu_vendor=intel")      # nothing to prebuild yet
        self.assertEqual(SP.status(empty, vendor="intel", recommend_first=True)[0], "unavailable")
        self.ship("rov", record(1, 2))
        self.assertEqual(SP.status(plan, vendor="intel", recommend_first=True)[0], "recommended")
        self.stamp(plan)
        self.assertEqual(SP.status(plan, vendor="intel", recommend_first=True)[0], "done")
        self.drivers = [("Intel(R) UHD Graphics", r"PCI\VEN_8086&DEV_9BC4", "31.0.101.2141")] + DRIVERS[1:]
        self.assertEqual(SP.status(plan, vendor="intel", recommend_first=True),
                         ("stale", "Your graphics driver changed since the last prebuild."))
        vulkan = plan_in(self.tmp, "--gpu_backend=vulkan")
        self.assertEqual(SP.status(vulkan, recommend_first=True), SP.status(vulkan))     # Vulkan's step is its own
        self.assertEqual(SP.status(plan, "Rebuild needed", recommend_first=True), ("rebuild", "Rebuild needed"))


class StaleTests(Base):
    def setUp(self):
        super().setUp()
        self.plan = plan_in(self.tmp, "--gpu_vendor=intel")
        write_store(self.plan, "rov", record(1, 2))
        self.stamp(self.plan)

    def test_done(self):
        self.assertEqual(SP.status(self.plan), ("done", "456 pipelines ready, built in 80 s."))

    def test_render_target_path_change(self):
        self.assertEqual(SP.status(plan_in(self.tmp, "--gpu_vendor=intel", "--render_target_path_d3d12=rtv"))[0],
                         "unavailable")   # nothing stored for RTV
        write_store(self.plan, "rtv", record(1, 2))
        rtv = plan_in(self.tmp, "--gpu_vendor=intel", toml='gpu_backend = "d3d12"\nrender_target_path_d3d12 = "rtv"\n')
        self.assertEqual(SP.status(rtv), ("stale", "Your graphics settings changed since the last prebuild."))
        # Written explicitly, the path the game takes anyway is no change.
        self.assertEqual(SP.status(plan_in(self.tmp, "--gpu_vendor=intel", "--render_target_path_d3d12=rov"))[0],
                         "done")

    def test_adapter_change(self):
        self.assertEqual(SP.status(plan_in(self.tmp, "--gpu_vendor=intel", "--d3d12_adapter=1",
                                           "--render_target_path_d3d12=rov")),
                         ("stale", "Your graphics settings changed since the last prebuild."))
        self.assertEqual(SP.status(plan_in(self.tmp, toml='gpu_backend = "d3d12"\ngpu_vendor = "intel"\n'))[0], "done")
        self.assertEqual(SP.status(plan_in(self.tmp), vendor="intel")[0], "done")

    def test_scene_msaa_change(self):
        # #1090: with no mode list shipped, changing Scene anti-aliasing selects the same list and stays done.
        off = plan_in(self.tmp, "--gpu_vendor=intel", toml='gpu_backend = "d3d12"\nscene_msaa = "off"\n')
        self.assertEqual(SP.status(off)[0], "done")
        self.assertEqual(SP.status(plan_in(self.tmp, "--gpu_vendor=intel", "--scene_msaa=off"))[0], "done")
        self.assertEqual(SP.status(plan_in(self.tmp, "--gpu_vendor=intel", "--scene_msaa=game"))[0], "done")
        # Once a distinct mode list ships, switching to that mode invalidates the stamp.
        self.ship("rov", record(1), record(2))
        self.stamp(self.plan)
        self.assertEqual(SP.status(off)[0], "done")
        self.ship("rov", record(1), mode="off")
        self.assertEqual(SP.status(off)[0], "stale")
        self.assertEqual(SP.status(self.plan)[0], "done")

    def test_scene_msaa_is_case_sensitive(self):
        # Matches scene_tiling.h ParseMode: only lowercase '2x' and 'off' are recognized; anything else is 'game'.
        self.assertEqual(SP.d3d12_scene_msaa(plan_in(self.tmp, "--scene_msaa=Off")), "game")
        self.assertEqual(SP.d3d12_scene_msaa(plan_in(self.tmp, "--scene_msaa=2X")), "game")
        self.assertEqual(SP.d3d12_scene_msaa(plan_in(self.tmp, "--scene_msaa=off")), "off")
        self.assertEqual(SP.d3d12_scene_msaa(plan_in(self.tmp, "--scene_msaa=2x")), "2x")

    def test_old_game_stamp_stays_valid_until_the_selected_list_changes(self):
        self.ship("rov", record(1), record(2))
        self.stamp(self.plan)
        stamp = SP.read_stamp(self.plan, "d3d12")
        del stamp["scene_msaa"]
        with mock.patch.object(SP, "read_stamp", return_value=stamp):
            self.assertEqual(SP.status(self.plan)[0], "done")
            self.ship("rov", record(1), mode="off")
            self.assertEqual(SP.status(self.plan)[0], "done")
            self.ship("rov", record(2), mode="game")
            self.assertEqual(SP.status(self.plan)[0], "stale")

    def test_explicit_2x_overrides_toml_and_selects_only_its_path(self):
        plan = plan_in(self.tmp, "--gpu_vendor=intel", "--scene_msaa=2x",
                       toml='gpu_backend = "d3d12"\nscene_msaa = "off"\n')
        self.ship("rtv", record(3), mode="2x")
        self.ship("rov", record(4), mode="off")
        self.ship("rov", record(5), mode="2x")
        self.assertEqual(SP.d3d12_identity(plan, "rov")["list_file"], "pipelines-4D5309C9.rov.2x.d3d12.xpso")

    def test_driver_change(self):
        self.drivers[0] = ("Intel(R) UHD Graphics", r"PCI\VEN_8086&DEV_9BC4", "31.0.101.2141")
        self.assertEqual(SP.status(self.plan), ("stale", "Your graphics driver changed since the last prebuild."))

    def test_another_vendors_driver_update_does_not_count(self):
        self.drivers[1] = ("NVIDIA GeForce GTX 1650 Ti", r"PCI\VEN_10DE&DEV_1F95", "32.0.15.6000")
        self.drivers.append(("Remote Display Adapter", "ROOT\\RDP", "1.0"))
        self.assertEqual(SP.status(self.plan)[0], "done")

    def test_list_or_game_update(self):
        self.ship("rov", record(9))
        self.assertIn("updated", SP.status(self.plan)[1])
        (self.lists / SP.D3D12_LIST_NAME.format(path="rov")).unlink()
        self.assertEqual(SP.status(self.plan)[0], "done")
        SP.plugin_file(self.plan).write_bytes(b"MZ new" + MARK)
        self.assertIn("updated", SP.status(self.plan)[1])

    def test_store_deleted(self):
        (SP.d3d12_store_dir(self.plan) / P.d3d12_store_name("rov")).unlink()
        self.assertEqual(SP.status(self.plan)[0], "unavailable")   # nothing left to build without a list
        self.ship("rov", record(9))
        self.stamp(self.plan)
        self.assertIn("deleted", SP.status(self.plan)[1])

    def test_cleared_driver_cache(self):
        root = Path(self.tmp) / "D3DSCache"
        (root / "696df4488fa72e63").mkdir(parents=True)
        (root / "696df4488fa72e63" / "a.idx").write_bytes(b"x")
        old = root / "e92cb9de"
        old.mkdir()
        os.utime(old, (1000, 1000))
        self.d3dscache = root
        self.stamp(self.plan)
        self.assertEqual(SP.read_stamp(self.plan, "d3d12")["d3dscache"], ["696df4488fa72e63"])
        self.assertEqual(SP.status(self.plan)[0], "done")
        __import__("shutil").rmtree(root / "696df4488fa72e63")
        self.assertEqual(SP.status(self.plan),
                         ("stale", "Windows cleared the graphics driver's shader cache since the last prebuild."))

    def test_a_run_on_a_warm_driver_cache_keeps_the_folders(self):
        """Prebuild again with a warm driver cache may write no D3DSCache folder: the folders of the last
        stamp that are still there stay recorded, so a later Disk Cleanup is still noticed."""
        root = Path(self.tmp) / "D3DSCache"
        (root / "696df4488fa72e63").mkdir(parents=True)
        (root / "gone").mkdir()
        self.d3dscache = root
        self.stamp(self.plan)
        self.assertEqual(SP.read_stamp(self.plan, "d3d12")["d3dscache"], ["696df4488fa72e63", "gone"])
        for d in root.iterdir():
            os.utime(d, (1000, 1000))
        __import__("shutil").rmtree(root / "gone")
        self.stamp(self.plan)     # nothing written during this run
        self.assertEqual(SP.read_stamp(self.plan, "d3d12")["d3dscache"], ["696df4488fa72e63"])
        self.assertEqual(SP.status(self.plan)[0], "done")
        __import__("shutil").rmtree(root / "696df4488fa72e63")
        self.assertEqual(SP.status(self.plan),
                         ("stale", "Windows cleared the graphics driver's shader cache since the last prebuild."))
        # A run after the cleanup writes its folders again; none written and none left: nothing recorded.
        self.stamp(self.plan)
        self.assertEqual(SP.read_stamp(self.plan, "d3d12")["d3dscache"], [])
        self.assertEqual(SP.status(self.plan)[0], "done")

    def test_overlapping_prebuilds_publish_complete_stamps(self):
        vk = plan_in(self.tmp, "--gpu_backend=vulkan")
        replace = os.replace
        for backend, write in (("vulkan", lambda n: SP.write_stamp(vk, {"pipelines": n}, {})),
                               ("d3d12", lambda n: self.stamp(self.plan, pipelines=n))):
            with self.subTest(backend=backend):
                # A second launcher finishes between the first writer's close and replace.
                def overlap(src, dst):
                    with mock.patch("os.replace", replace):
                        write(1234)
                    self.assertEqual(SP.read_stamp(self.plan, backend)["pipelines"], 1234)
                    replace(src, dst)

                with mock.patch("os.replace", overlap):
                    write(2)
                self.assertEqual(SP.read_stamp(self.plan, backend)["pipelines"], 2)

    def test_failed_stamp_replace_keeps_previous_stamp_and_cleans_up(self):
        folder = SP.prebuild_dir(self.plan)
        before = set(folder.iterdir())
        with mock.patch("os.replace", side_effect=OSError("full")), self.assertRaises(OSError):
            self.stamp(self.plan, pipelines=1)
        self.assertEqual(SP.read_stamp(self.plan, "d3d12")["pipelines"], 456)
        self.assertEqual(set(folder.iterdir()), before)

    def test_nvidia_switch_back_ignores_inactive_split_settings(self):
        (self.lists / SP.LIST_NAME).write_bytes(b"{}")
        native = "resolution_scale = 2\n"
        vk = plan_in(self.tmp, "--gpu_vendor=nvidia", toml=native)
        SP.write_stamp(vk, {"pipelines": 2}, {})
        # A preset imported while on Direct3D 12 can retain the old split size.
        preset = native + "[fh1]\noutput_width = 1920\noutput_height = 1080\nnative_scene_scale = 2\n"
        dx = plan_in(self.tmp, "--gpu_vendor=nvidia", toml='gpu_backend = "d3d12"\n' + preset)
        write_store(dx, "rtv", record(1, 2))
        self.stamp(dx, "nvidia")
        vk.toml_text = preset
        self.assertEqual(SP.status(vk)[0], "done")
        vk.toml_text += "scene_720p_native_hud = true\n"
        self.assertEqual(SP.status(vk)[0], "stale")
        SP.write_stamp(vk, {"pipelines": 2}, {})
        vk.toml_text = vk.toml_text.replace("native_scene_scale = 2", "native_scene_scale = 1")
        self.assertEqual(SP.status(vk)[0], "stale")
        self.assertEqual(SP.status(dx)[0], "done")

    def test_dlss_uses_its_own_scene_scale_after_switching_from_d3d12(self):
        (self.lists / SP.LIST_NAME).write_bytes(b"{}")
        plan = plan_in(self.tmp, "--gpu_backend=vulkan", "--fh1_upscaler=quality", "--resolution_scale=2")
        SP.write_stamp(plan, {"pipelines": 2}, {})
        plan.toml_text += "fh1_native_scene_scale = 2\n"
        self.assertEqual(SP.status(plan)[0], "done")
        plan.toml_text += "fh1_output_width = 1920\nfh1_output_height = 1080\n"
        self.assertEqual(SP.status(plan)[0], "stale")

    def test_vulkan_leftovers_never_count(self):
        """A Vulkan prebuild's stamp and driver cache files say nothing about Direct3D 12."""
        other = plan_in(self.sub("v"), "--gpu_vendor=intel")
        write_store(other, "rov", record(1, 2))
        local = SP.cache_root(other) / "shaders" / "local"
        local.mkdir(parents=True)
        (local / "4D5309C9-00008086-00009BC4-00800000-2026022820261018.vkpc").write_bytes(b"x")
        SP.write_stamp(other, {"pipelines": 1500, "seconds": 61.0}, {"pipelines": 1500})
        self.assertEqual(SP.status(other)[0], "none")
        # And the other way round: the Direct3D 12 stamp is not Vulkan's.
        vulkan = plan_in(self.tmp, "--gpu_backend=vulkan")
        self.assertEqual(SP.read_stamp(vulkan), None)


FAKE_GAME = textwrap.dedent('''
    import sys, time
    log = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--log_file=")][0]
    MODE = MODE_VALUE
    if "--ignore_term" in sys.argv:
        import signal
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    def w(f, s):
        f.write("[2026-12-09 08:35:22.937] [info] [gpu] [t9272] " + s + "\\n"); f.flush()
    with open(log, "a") as f:
        f.write("[2026-12-09 08:35:22.930] [info] [core] [t1] Initializing shader storage for title 4D5309C9...\\n")
        w(f, "SHADER_WARMUP: D3D12 begin")
        w(f, "Translated 525 shaders from the storage in 23 milliseconds")
        for done in (0, 22, 44, 711) if MODE != "silent" else ():
            w(f, f"SHADER_WARMUP: D3D12 progress {done}/711")
            time.sleep(0.03)
        if MODE == "stall":
            time.sleep(60)
        if MODE == "silent":
            time.sleep(60)
        w(f, "Created 711 graphics pipelines (not including reading the descriptions) from the storage in 8938 milliseconds")
        w(f, "SHADER_WARMUP: D3D12 complete in 8966 ms")
        if MODE == "old_sdk":
            time.sleep(60)    # the game goes on
        w(f, "SHADER_PREBUILD: complete, exiting")
    with open(log.replace("forza.log", "argv.txt"), "w") as f:
        f.write("\\n".join(sys.argv))
    sys.exit(0)
''')


class RunTests(Base):
    LIMITS = {"limit": 30, "stall": 30, "exit": 30}

    def run_fake(self, mode, *extra, **limits):
        script = Path(self.tmp) / "fake.py"
        script.write_text(FAKE_GAME.replace("MODE_VALUE", repr(mode)))
        plan = plan_in(self.tmp, "--store_shaders=false")
        plan.argv = [sys.executable, str(script), f"--log_file={self.tmp}/forza.log", "--store_shaders=false", *extra]
        seen = []

        def start(*a, **k):
            proc = subprocess.Popen(*a, **k)
            self.procs.append(proc)
            self.addCleanup(lambda: proc.poll() is None and (proc.kill(), proc.wait()))
            return proc
        self.procs = []
        # Tool checks can run in other launcher threads. Only watch the prebuild's game process.
        process = SimpleNamespace(Popen=start, DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT,
                                  TimeoutExpired=subprocess.TimeoutExpired)
        with mock.patch("forza_launcher.game.clean_shm"), mock.patch.object(SP, "subprocess", process):
            result = SP.run_game(plan, lambda d, t, part: seen.append((d, t, part)), log=lambda _t: None, poll=0.02,
                                 d3d12=dict(self.LIMITS, **limits))
        return result, seen

    def assert_stopped(self, sig=signal.SIGTERM):
        """The game process is gone, ended by run_game (not left running behind the error)."""
        self.assertEqual(len(self.procs), 1)
        proc = self.procs[0]
        self.assertIsNotNone(proc.returncode, "the game was left running")
        if not paths.IS_WINDOWS:
            self.assertEqual(proc.returncode, -sig)
            with self.assertRaises(ProcessLookupError):
                os.kill(proc.pid, 0)

    def test_counts_from_the_direct3d_12_lines(self):
        result, seen = self.run_fake("ok")
        self.assertEqual(result["pipelines"], 711)
        self.assertEqual(seen[-1], (711, 711, 1))
        argv = (Path(self.tmp) / "argv.txt").read_text().splitlines()
        # The run always stores shaders: the player's --store_shaders=false would make the game refuse it.
        self.assertNotIn("--store_shaders=false", argv)
        self.assertEqual(argv[-3:], ["--log_level=info", "--store_shaders=true", "--shader_prebuild_only=true"])

    def test_vulkan_command_is_unchanged(self):
        plan = plan_in(self.tmp, "--store_shaders=false")
        self.assertEqual(SP.prebuild_command(plan)[-3:], ["--store_shaders=false", "--log_level=info",
                                                          "--shader_prebuild_only=true"])

    def test_a_game_that_does_not_exit_is_stopped(self):
        t = time.monotonic()
        with self.assertRaises(SP.PrebuildError) as cm:
            self.run_fake("old_sdk", exit=0.5)
        self.assertEqual(str(cm.exception), SP.D3D12_DID_NOT_EXIT)
        self.assertLess(time.monotonic() - t, 30)
        self.assert_stopped()

    def test_stalled_progress_is_stopped(self):
        with self.assertRaises(SP.PrebuildError) as cm:
            self.run_fake("stall", stall=0.6)
        self.assertIn("no progress", str(cm.exception))
        self.assert_stopped()

    def test_the_total_limit(self):
        # Without progress lines (no stall check) only the total limit ends it.
        with self.assertRaises(SP.PrebuildError) as cm:
            self.run_fake("silent", limit=1.0, stall=0.1)
        self.assertIn("did not finish", str(cm.exception))
        self.assert_stopped()

    @unittest.skipIf(paths.IS_WINDOWS, "terminate() is TerminateProcess on Windows: nothing can ignore it")
    def test_a_game_that_ignores_terminate_is_killed(self):
        t = time.monotonic()
        with mock.patch.object(SP, "STOP_GRACE", 0.5), self.assertRaises(SP.PrebuildError):
            self.run_fake("old_sdk", "--ignore_term", exit=0.5)
        self.assert_stopped(signal.SIGKILL)
        self.assertLess(time.monotonic() - t, 30)

    def test_stop_terminates_then_kills(self):
        calls = []

        class Proc:
            def terminate(self):
                calls.append("terminate")

            def wait(self, timeout=None):
                calls.append(("wait", timeout))
                if timeout is not None:
                    raise subprocess.TimeoutExpired("forza", timeout)

            def kill(self):
                calls.append("kill")
        SP._stop(Proc())
        self.assertEqual(calls, ["terminate", ("wait", SP.STOP_GRACE), "kill", ("wait", None)])


class WholeStepTests(Base):
    """The step with a shipped list: seed, run, stamp."""

    def test_seed_run_and_stamp(self):
        ps, vs = bytes(range(64)), bytes(range(100, 148))
        hv, hp = xxh3_64(vs), xxh3_64(ps)
        self.ship("rov", record(hv, hp), record(hv, hp, salt=1), record(hv, 0x42))
        recipes = Path(self.tmp) / "recipes.json"
        P.write_list(str(recipes), {"format": 2, "title": "4D5309C9", "storage_versions": [], "pipelines": [],
                                    "shaders": {f"{hv:016X}": {"type": "vs", "from": "file"},
                                                f"{hp:016X}": {"type": "ps", "from": "file"}}})
        src = Path(self.tmp) / "a.fxobj"
        hdr = lambda magic, u: struct.pack(">9I", magic, 0x2C, len(u), 0, 0, 0, 0x24, 0, 0) + struct.pack(">2I", 0, len(u)) + u  # noqa: E731
        src.write_bytes(b"\0" * 7 + hdr(0x102A1100, ps) + hdr(0x102A1101, vs))
        script = Path(self.tmp) / "fake.py"
        script.write_text(FAKE_GAME.replace("MODE_VALUE", repr("ok")))
        plan = plan_in(self.tmp, "--gpu_vendor=intel")
        plan.argv = [sys.executable, str(script), f"--user_data_root={self.tmp}/ud",
                     f"--log_file={self.tmp}/forza.log", "--gpu_vendor=intel"]
        SP.plugin_file(plan).write_bytes(MARK)
        cfg = SimpleNamespace(gpu_vendor=lambda: "intel")
        notes = []
        with mock.patch.object(SP, "d3d12_recipe_files", return_value=[recipes]), \
                mock.patch.object(SP, "game_sources", return_value=[str(src)]), \
                mock.patch("forza_launcher.game.clean_shm"):
            text = SP.prebuild_d3d12(cfg, None, plan, log=notes.append)
        self.assertIn("711 pipelines built", text)
        stored = P.read_d3d12(str(SP.d3d12_store_dir(plan) / "4D5309C9.rov.d3d12.xpso"))
        self.assertEqual(len(stored["records"]), 2)   # the one with an unknown pixel shader is left out
        self.assertFalse((SP.d3d12_store_dir(plan) / "4D5309C9.rtv.d3d12.xpso").exists())
        self.assertTrue(any("2 of 3 listed pipelines added" in n for n in notes), notes)
        stamp = SP.read_stamp(plan, "d3d12")
        self.assertEqual((stamp["path"], stamp["pipelines"], stamp["added"]), ("rov", 711, 2))
        self.assertEqual(SP.status(plan)[0], "done")
        self.assertIsNone(SP.read_stamp(plan))   # Vulkan's stays untouched

    def test_seed_uses_capture_membership_including_shared_draws(self):
        ps, vs = bytes(range(64)), bytes(range(100, 148))
        hv, hp = xxh3_64(vs), xxh3_64(ps)
        r1x = record(hv, hp, salt=1, msaa=0)
        r4x = record(hv, hp, salt=2, msaa=2)
        recipes = Path(self.tmp) / "recipes.json"
        P.write_list(str(recipes), {"format": 2, "title": "4D5309C9", "storage_versions": [], "pipelines": [],
                                    "shaders": {f"{hv:016X}": {"type": "vs", "from": "file"},
                                                f"{hp:016X}": {"type": "ps", "from": "file"}}})
        src = Path(self.tmp) / "a.fxobj"
        hdr = lambda magic, u: struct.pack(">9I", magic, 0x2C, len(u), 0, 0, 0, 0x24, 0, 0) + struct.pack(">2I", 0, len(u)) + u  # noqa: E731
        src.write_bytes(b"\0" * 7 + hdr(0x102A1100, ps) + hdr(0x102A1101, vs))
        cfg = SimpleNamespace(gpu_vendor=lambda: "intel")
        # Each capture can include draws at either sample count. A missing mode falls back
        # to the whole combined list, even when another mode has its own list.
        extra = record(hv, hp, salt=3, msaa=2)
        self.ship("rov", r1x, r4x, extra)
        self.ship("rov", r1x, r4x, mode="off")
        self.ship("rov", r1x, extra, mode="game")
        for setting, expected in (("off", [r1x, r4x]), ("game", [r1x, extra]), ("2x", [r1x, r4x, extra])):
            with self.subTest(scene_msaa=setting):
                plan = plan_in(self.sub(f"msaa_{setting}"), "--gpu_vendor=intel",
                               toml=f'gpu_backend = "d3d12"\nscene_msaa = "{setting}"\n')
                with mock.patch.object(SP, "d3d12_recipe_files", return_value=[recipes]), \
                        mock.patch.object(SP, "game_sources", return_value=[str(src)]):
                    seeded = SP.seed_d3d12(cfg, None, plan, "rov", log=lambda _t: None)
                self.assertEqual((seeded["listed"], seeded["added"]), (len(expected), len(expected)))
                stored = P.read_d3d12(str(SP.d3d12_store_dir(plan) / "4D5309C9.rov.d3d12.xpso"), path="rov")
                self.assertEqual(stored["records"], expected)

    def test_off_fallback_keeps_both_sample_counts_and_existing_records(self):
        plan = plan_in(self.tmp, "--gpu_vendor=intel", "--scene_msaa=off")
        vs = bytes(range(32))
        hv = xxh3_64(vs)
        own = record(hv, salt=9)
        write_store(plan, "rov", own)
        r1x, r4x = record(hv, msaa=0), record(hv, msaa=2)
        self.ship("rov", r1x, r4x)
        self.ship("rov", r1x, mode="game")
        self.ship("rtv", r1x, mode="off")
        store = SP.d3d12_store_dir(plan)
        with mock.patch.object(SP, "game_sources", return_value=[]), \
                mock.patch.object(SP, "d3d12_recipe_files", return_value=[]), \
                mock.patch.object(P, "d3d12_build_shaders", return_value=({hv: (0, vs)}, {})) as build:
            result = SP.seed_d3d12(None, None, plan, "rov", log=lambda _: None)
        self.assertEqual(build.call_args.args[0], [r1x, r4x])
        self.assertEqual((result["listed"], result["kept"], result["added"]), (2, 1, 2))
        self.assertEqual(P.read_d3d12(str(store / P.d3d12_store_name("rov")))["records"], [own, r1x, r4x])

    def test_seed_replaces_mismatched_store(self):
        # #1090: seed_d3d12 passes replace_mismatched=True so an old-version store is moved aside instead of failing.
        ps, vs = bytes(range(64)), bytes(range(100, 148))
        hv, hp = xxh3_64(vs), xxh3_64(ps)
        self.ship("rov", record(hv, hp, msaa=2))
        recipes = Path(self.tmp) / "recipes.json"
        P.write_list(str(recipes), {"format": 2, "title": "4D5309C9", "storage_versions": [], "pipelines": [],
                                    "shaders": {f"{hv:016X}": {"type": "vs", "from": "file"},
                                                f"{hp:016X}": {"type": "ps", "from": "file"}}})
        src = Path(self.tmp) / "a.fxobj"
        hdr = lambda magic, u: struct.pack(">9I", magic, 0x2C, len(u), 0, 0, 0, 0x24, 0, 0) + struct.pack(">2I", 0, len(u)) + u  # noqa: E731
        src.write_bytes(b"\0" * 7 + hdr(0x102A1100, ps) + hdr(0x102A1101, vs))
        plan = plan_in(self.sub("mismatched"), "--gpu_vendor=intel")
        store_dir = SP.d3d12_store_dir(plan)
        store_dir.mkdir(parents=True, exist_ok=True)
        # Wrong render target path header inside the ROV store file: triggers D3D12StoreError unless replaced.
        (store_dir / P.d3d12_store_name("rov")).write_bytes(P.d3d12_header("rtv") + record(1, 2))
        cfg = SimpleNamespace(gpu_vendor=lambda: "intel")
        with mock.patch.object(SP, "d3d12_recipe_files", return_value=[recipes]), \
                mock.patch.object(SP, "game_sources", return_value=[str(src)]):
            seeded = SP.seed_d3d12(cfg, None, plan, "rov", log=lambda _t: None)
        self.assertEqual(seeded["added"], 1)
        self.assertEqual(seeded["moved_aside"], ["4D5309C9.rov.d3d12.xpso.old"])
        self.assertTrue((store_dir / "4D5309C9.rov.d3d12.xpso.old").is_file())

    def test_prebuild_time_limit_scales_with_stored_pipelines(self):
        # #1090: prebuild_d3d12 must pass a non-zero per-pipeline time allowance to run_game.
        self.assertGreater(SP.D3D12_LIMIT_PER_PIPELINE, 0)
        plan = plan_in(self.sub("limits"), "--gpu_vendor=intel")
        write_store(plan, "rov", record(1, 2, salt=1), record(3, 4, salt=2), record(5, 6, salt=3))
        cfg = SimpleNamespace(gpu_vendor=lambda: "intel")
        seen = {}

        def fake_run(_plan, _progress, _cancelled, _log, d3d12=None):
            seen["d3d12"] = d3d12
            return {"pipelines": 3, "seconds": 1.0, "started": time.time()}

        with mock.patch.object(SP, "run_game", side_effect=fake_run):
            SP.prebuild_d3d12(cfg, None, plan, log=lambda _t: None)
        self.assertEqual(seen["d3d12"]["limit"], SP.D3D12_LIMIT_BASE + SP.D3D12_LIMIT_PER_PIPELINE * 3)
        self.assertGreater(seen["d3d12"]["limit"], SP.D3D12_LIMIT_BASE)


class RealLookupTests(unittest.TestCase):
    """Unmocked tests of d3d12_list_path and d3d12_recipe_files (#1090)."""

    def test_list_lookup_respects_render_target_path(self):
        rov = SP.d3d12_list_path("rov")
        self.assertIsNotNone(rov)
        self.assertEqual(rov.name, "pipelines-4D5309C9.rov.d3d12.xpso")
        rtv = SP.d3d12_list_path("rtv")
        self.assertTrue(rtv is None or rtv.name == "pipelines-4D5309C9.rtv.d3d12.xpso")

    def test_recipe_files_include_d3d12_recipes_for_all_shipped_records(self):
        files = SP.d3d12_recipe_files()
        names = [f.name for f in files]
        self.assertIn("pipelines-4D5309C9.json", names)
        self.assertIn("pipelines-4D5309C9.d3d12.json", names)
        shipped = P.read_d3d12(str(SP.d3d12_list_path("rov")), path="rov")
        have = P.recipe_hashes([P.load_list(str(f)) for f in files])
        without = [r for r in shipped["records"] if any(h and h not in have for h in P.record_shaders(r))]
        self.assertEqual(without, [])


class DisplayDriverTests(unittest.TestCase):
    def test_vendor_filter_and_virtual_adapters(self):
        self.assertEqual(gpu.display_drivers("intel", DRIVERS),
                         ["Intel(R) UHD Graphics|pci\\ven_8086&dev_9bc4|31.0.101.2115"])
        self.assertEqual(len(gpu.display_drivers("", DRIVERS)), 2)   # the basic display adapter is left out
        self.assertEqual(gpu.display_drivers("nvidia", DRIVERS)[0].split("|")[2], "32.0.15.5597")
        self.assertEqual(gpu.display_drivers("intel", [("Intel(R) Iris(R) Xe", "", "31.0.101.5186")]),
                         ["Intel(R) Iris(R) Xe||31.0.101.5186"])

    def test_not_windows(self):
        with mock.patch.object(gpu, "IS_WINDOWS", False):
            self.assertEqual(gpu.display_driver_entries(), [])


if __name__ == "__main__":
    unittest.main()
