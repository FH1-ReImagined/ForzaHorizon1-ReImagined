"""Battery saver (#140): the power source from a fake sysfs, the Deck check, when it applies, what
it sets for one start (never the player's settings) and the in-game menu's save under it."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import config, game, gpu, ingame, power, schema
from forza_launcher.config import Config


def supply(root, name, **files):
    d = Path(root) / "class/power_supply" / name
    d.mkdir(parents=True)
    for k, v in files.items():
        (d / k).write_text(f"{v}\n")


def deck_dmi(root, board="Galileo"):
    d = Path(root) / "devices/virtual/dmi/id"
    d.mkdir(parents=True)
    (d / "board_name").write_text(board + "\n")
    (d / "board_vendor").write_text("Valve\n")


def deck(root, online, status):
    """The Deck's own supplies: ACAD (the charger) and BAT1."""
    deck_dmi(root)
    supply(root, "ACAD", type="Mains", online=online)
    supply(root, "BAT1", type="Battery", status=status, present=1, scope="System")


class PowerSource(unittest.TestCase):
    def source(self, build):
        with tempfile.TemporaryDirectory() as t:
            build(t)
            return power.power_source(t)

    def test_deck_unplugged_is_on_battery(self):
        self.assertEqual(self.source(lambda t: deck(t, 0, "Discharging")), power.BATTERY)

    def test_deck_plugged_in_is_on_mains_even_when_not_charging(self):
        self.assertEqual(self.source(lambda t: deck(t, 1, "Charging")), power.MAINS)
        self.assertEqual(self.source(lambda t: deck(t, 1, "Not charging")), power.MAINS)
        self.assertEqual(self.source(lambda t: deck(t, 1, "Full")), power.MAINS)

    def test_charger_offline_without_a_status_is_battery(self):
        def build(t):
            supply(t, "ACAD", type="Mains", online=0)
            supply(t, "BAT1", type="Battery", status="Unknown")
        self.assertEqual(self.source(build), power.BATTERY)

    def test_usb_c_charger_counts_as_mains(self):
        def build(t):
            supply(t, "ACAD", type="Mains", online=0)
            supply(t, "ucsi-source-psy-USBC000-001", type="USB", online=1)
            supply(t, "BAT1", type="Battery", status="Discharging")
        self.assertEqual(self.source(build), power.MAINS)

    def test_desktop_without_a_battery_is_unknown(self):
        self.assertEqual(self.source(lambda t: None), "")
        self.assertEqual(self.source(lambda t: supply(t, "AC", type="Mains", online=1)), "")

    def test_a_controllers_battery_is_not_the_systems(self):
        def build(t):
            supply(t, "ps-controller-battery-aa-bb", type="Battery", status="Discharging", scope="Device")
            supply(t, "hidpp_battery_0", type="Battery", status="Discharging", scope="Device")
        self.assertEqual(self.source(build), "")

    def test_empty_bay_and_full_battery_without_charger_info_are_unknown(self):
        self.assertEqual(self.source(lambda t: supply(t, "BAT0", type="Battery", status="Discharging",
                                                       present=0)), "")
        self.assertEqual(self.source(lambda t: supply(t, "BAT0", type="Battery", status="Full")), "")


class Decide(unittest.TestCase):
    def setUp(self):
        # Exercise the Linux policy on every host, retaining the explicit Windows guard test.
        platform = patch.object(power, "IS_WINDOWS", False)
        platform.start()
        self.addCleanup(platform.stop)

    def decide(self, mode, build, **settings):
        with tempfile.TemporaryDirectory() as t:
            build(t)
            return power.decide({**schema.defaults(), **settings, "battery_saver": mode}, t)

    def test_off_never_applies(self):
        self.assertFalse(self.decide("off", lambda t: deck(t, 0, "Discharging")).active)

    def test_on_applies_anywhere(self):
        s = self.decide("on", lambda t: None, frame_rate=60, resolution_scale=2)
        self.assertTrue(s.active)
        self.assertEqual(s.settings, {"frame_rate": 30, "resolution_scale": 1, "scene_msaa": "off"})
        self.assertIn("--gpu_wait_blocking=true", s.flags)
        self.assertIn("30 fps", s.note())

    def test_a_rate_for_a_40_hz_screen_stays(self):
        """20 and 40 divide a Deck's screen at 40 Hz, which 30 does not: battery saver keeps them."""
        for rate in (20, 40):
            s = self.decide("on", lambda t: None, frame_rate=rate, scene_msaa="off")
            self.assertEqual(s.settings, {})
            self.assertIn(f"{rate} fps", s.note())
        s = self.decide("on", lambda t: None, frame_rate=30, scene_msaa="2x")
        self.assertEqual((s.settings, s.frame_rate), ({"scene_msaa": "off"}, 30))

    def test_auto_applies_on_a_deck_on_battery_only(self):
        s = self.decide("auto", lambda t: deck(t, 0, "Discharging"), frame_rate=60)
        self.assertTrue(s.active)
        self.assertEqual(s.reason, "on battery")
        s = self.decide("auto", lambda t: deck(t, 1, "Charging"), frame_rate=60)
        self.assertFalse(s.active)
        self.assertEqual((s.reason, s.settings, s.flags), ("on mains power", {}, []))

    def test_auto_does_not_apply_on_a_laptop(self):
        def laptop(t):
            supply(t, "AC", type="Mains", online=0)
            supply(t, "BAT0", type="Battery", status="Discharging")
        s = self.decide("auto", laptop)
        self.assertEqual((s.active, s.reason), (False, "not a Steam Deck"))

    def test_heavy_filters_become_fsr_1(self):
        s = self.decide("on", lambda t: None, present_effect="fsr3", forza_antialiasing="smaa")
        self.assertEqual(s.settings["present_effect"], "fsr")
        self.assertEqual(s.settings["forza_antialiasing"], "game")
        s = self.decide("on", lambda t: None, present_effect="fsr", frame_rate=30, scene_msaa="off")
        self.assertEqual(s.settings, {})   # the Deck preset already is the lightest
        self.assertTrue(s.active)

    def test_windows_never_applies(self):
        with patch.object(power, "IS_WINDOWS", True):
            self.assertFalse(self.decide("on", lambda t: None).active)

    def test_auto_warns_off_the_deck(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertIn("not a Steam Deck", power.setting_warning("auto", t))
            deck_dmi(t)
            self.assertEqual(power.setting_warning("auto", t), "")
        self.assertEqual(power.setting_warning("on", "/nonexistent"), "")


class LaunchPlan(unittest.TestCase):
    def setUp(self):
        platform = patch.object(power, "IS_WINDOWS", False)
        platform.start()
        self.addCleanup(platform.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.sysfs = t / "sys"
        self.cfg = Config(t / "launcher.json")
        self.cfg.advanced["data_root"] = str(t / "home")
        self.cfg.online["mode"] = "offline"
        self.cfg.settings.update(frame_rate=60, resolution_scale=2, present_effect="fsr")
        self.install = game.GameInstall(t / "rt", t / "rt" / game.EXE)
        (t / "rt").mkdir()
        patcher = patch.object(power, "SYSFS", str(self.sysfs))
        patcher.start()
        self.addCleanup(patcher.stop)

    def plan(self, write=False, **kw):
        return game.build_plan(self.cfg, self.install, write=write, log=lambda _t: None, **kw)

    def test_off_starts_with_the_players_settings(self):
        plan = self.plan()
        self.assertIn("frame_rate = 60", plan.toml_text)
        self.assertNotIn("--gpu_wait_blocking=true", plan.argv)

    def flags(self, argv):
        """The --name of each flag in argv, in order (a flag the game would get twice shows twice)."""
        return [a[2:].split("=", 1)[0] for a in argv if a.startswith("--")]

    def test_on_starts_light_and_keeps_the_players_settings(self):
        # #1092 step 4: Battery saver's values go on the command line, where the game takes them as set for this
        # start (a Frame rate saved in the game's Graphics screen does not override them, and a Save there does
        # not store them); forza.toml keeps the player's own.
        self.cfg.settings["battery_saver"] = "on"
        plan = self.plan(write=True)
        self.assertIn("frame_rate = 60", plan.toml_text)
        self.assertIn("resolution_scale = 2", plan.toml_text)
        self.assertNotIn("scene_msaa", plan.toml_text)
        self.assertNotIn("battery_saver", plan.toml_text)     # the launcher's own
        self.assertEqual(plan.toml_text, (self.install.dir / "forza.toml").read_text(encoding="utf-8"))
        for flag in ("--frame_rate=30", "--resolution_scale=1", "--scene_msaa=off", "--gpu_wait_blocking=true"):
            self.assertIn(flag, plan.argv)
        flags = self.flags(plan.argv)
        self.assertEqual(len(flags), len(set(flags)), "no flag twice")
        # what the game gets: forza.toml, then the command line over it (the crash report's view)
        from forza_launcher import crash_report
        sent = crash_report.launch_context(self.cfg, plan)["settings"]
        self.assertEqual((str(sent["frame_rate"]), str(sent["scene_msaa"])), ("30", "off"))
        self.assertTrue(any("Battery saver" in n for n in plan.notes))
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["resolution_scale"]), (60, 2))
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["frame_rate"], 60)
        self.assertEqual(saved.d["power"]["applied"], {"frame_rate": 30, "resolution_scale": 1, "scene_msaa": "off"})

    def test_extra_arguments_still_win(self):
        # The game takes neither value of a flag given twice: Battery saver leaves a flag the extra arguments name.
        self.cfg.settings["battery_saver"] = "on"
        self.cfg.advanced["extra_args"] = "--gpu_wait_blocking=false --frame_rate=40"
        argv = self.plan().argv
        self.assertIn("--gpu_wait_blocking=false", argv)
        self.assertIn("--frame_rate=40", argv)
        self.assertIn("--resolution_scale=1", argv)
        flags = self.flags(argv)
        self.assertEqual(flags.count("gpu_wait_blocking"), 1)
        self.assertEqual(flags.count("frame_rate"), 1)

    def test_vr_values_win_over_battery_saver(self):
        # VR passes 72 fps and render scale 2 on the command line: they stay, once each.
        self.cfg.settings.update(battery_saver="on", vr_picture="game")
        argv = self.plan(vr=True).argv
        self.assertIn("--frame_rate=72", argv)
        self.assertIn("--resolution_scale=2", argv)
        self.assertIn("--scene_msaa=off", argv)
        flags = self.flags(argv)
        self.assertEqual(len(flags), len(set(flags)), "no flag twice")

    def test_a_start_without_battery_saver_is_unchanged(self):
        # Off, Auto on mains power and the shader prebuild's plan (battery_saver=False): the same command line and
        # forza.toml, no Battery saver flag.
        base = self.plan()
        for flag in ("--frame_rate=30", "--resolution_scale=1", "--scene_msaa=off", "--gpu_wait_blocking=true"):
            self.assertNotIn(flag, base.argv)
        self.cfg.settings["battery_saver"] = "auto"
        deck(self.sysfs, 1, "Charging")
        for plan in (self.plan(), self.plan(battery_saver=False)):
            self.assertEqual((plan.argv, plan.toml_text), (base.argv, base.toml_text))
        self.cfg.settings["battery_saver"] = "on"
        plan = self.plan(battery_saver=False)
        self.assertEqual((plan.argv, plan.toml_text), (base.argv, base.toml_text))

    def test_values_at_the_players_own_need_no_flag(self):
        # A rate the saver keeps (40 for a 40 Hz screen) and render scale 1 change nothing.
        self.cfg.settings.update(battery_saver="on", frame_rate=40, resolution_scale=1)
        plan = self.plan()
        self.assertIn("frame_rate = 40", plan.toml_text)
        self.assertNotIn("frame_rate", self.flags(plan.argv))
        self.assertNotIn("resolution_scale", self.flags(plan.argv))
        self.assertIn("--scene_msaa=off", plan.argv)

    def test_match_display_under_battery_saver(self):
        # Match display (frame_rate 0): forza.toml gets the player's own rate as a start without Battery saver
        # writes it, and the command line 30 unless that rate is one the saver keeps (or 30 already).
        self.cfg.settings.update(frame_rate=0)
        own = self.plan()
        self.cfg.settings["battery_saver"] = "on"
        plan = self.plan(write=True)
        self.assertEqual(plan.toml_text, own.toml_text)
        rate = self.cfg.effective_settings()["frame_rate"]
        if rate in (20, 30, 40):
            self.assertNotIn("frame_rate", self.flags(plan.argv))
        else:
            self.assertIn("--frame_rate=30", plan.argv)
        self.assertEqual(Config(self.cfg.path).settings["frame_rate"], 0)   # Match display stays the choice

    def test_a_rex_variable_in_the_extra_environment_still_wins(self):
        # REX_FRAME_RATE beat forza.toml's 30 before; a --frame_rate=30 would beat it, so it is left out.
        self.cfg.settings["battery_saver"] = "on"
        self.cfg.advanced["extra_env"] = "REX_FRAME_RATE=60\nREX_GPU_WAIT_BLOCKING=false"
        plan = self.plan()
        flags = self.flags(plan.argv)
        self.assertNotIn("frame_rate", flags)
        self.assertNotIn("gpu_wait_blocking", flags)
        self.assertIn("--resolution_scale=1", plan.argv)
        self.assertEqual(plan.env.get("REX_FRAME_RATE"), "60")

    def test_the_prebuild_status_plans_for_the_players_settings(self):
        # The Setup page compares the prebuild's record with this plan: Battery saver's --resolution_scale=1 would
        # say "Your graphics settings changed since the last prebuild" on every start on battery.
        from forza_launcher import shader_prebuild
        self.cfg.settings["battery_saver"] = "on"
        built = shader_prebuild.store_key(self.plan(battery_saver=False))
        self.assertEqual(shader_prebuild.store_key(shader_prebuild.status_plan(self.cfg, self.install)), built)
        self.assertNotEqual(shader_prebuild.store_key(self.plan()), built)

    def test_fsr3_becomes_fsr1_on_the_command_line(self):
        self.cfg.settings.update(battery_saver="on", present_effect="fsr3", fsr3_mode="quality", resolution="1080p",
                                 fsr3_output_resolution="1080p")
        plan = self.plan()
        self.assertIn('present_effect = "fsr3"', plan.toml_text)
        self.assertIn("--present_effect=fsr", plan.argv)
        self.assertFalse(any(a.startswith("--fsr3_mode") for a in plan.argv))

    def test_auto_on_a_deck_follows_the_charger(self):
        self.cfg.settings["battery_saver"] = "auto"
        deck(self.sysfs, 0, "Discharging")
        plan = self.plan()
        self.assertIn("frame_rate = 60", plan.toml_text)
        self.assertIn("--frame_rate=30", plan.argv)
        (self.sysfs / "class/power_supply/ACAD/online").write_text("1\n")
        (self.sysfs / "class/power_supply/BAT1/status").write_text("Charging\n")
        plan = self.plan()
        self.assertIn("frame_rate = 60", plan.toml_text)
        self.assertNotIn("--frame_rate=30", plan.argv)

    def test_shader_prebuild_plans_for_the_players_settings(self):
        self.cfg.settings["battery_saver"] = "on"
        plan = self.plan(battery_saver=False)
        self.assertIn("frame_rate = 60", plan.toml_text)
        self.assertNotIn("--gpu_wait_blocking=true", plan.argv)

    def test_a_menu_save_under_battery_saver_keeps_the_players_rate(self):
        self.cfg.settings["battery_saver"] = "on"
        self.plan(write=True)
        pending = Path(self.cfg.advanced["data_root"]) / ingame.FILENAME
        pending.parent.mkdir(parents=True, exist_ok=True)
        pending.write_text(json.dumps({"version": 1, "settings": {
            "frame_rate": "30", "resolution_scale": "1", "anisotropic_override": "2"}}))
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        self.assertEqual(self.cfg.settings["frame_rate"], 60)
        self.assertEqual(self.cfg.settings["resolution_scale"], 2)
        self.assertEqual(self.cfg.settings["anisotropic_override"], 2)
        # a start on mains power forgets what was forced
        self.cfg.settings["battery_saver"] = "off"
        self.plan(write=True)
        self.assertIsNone(Config(self.cfg.path).d["power"]["applied"])

    def save_in_game(self, **rows):
        pending = Path(self.cfg.advanced["data_root"]) / ingame.FILENAME
        pending.parent.mkdir(parents=True, exist_ok=True)
        pending.write_text(json.dumps({"version": 1, "settings": rows}))

    def test_fsr3_turned_on_in_the_game_under_battery_saver_brings_its_anti_aliasing(self):
        # #1169: SMAA in the launcher, and Battery saver started the game with the game's own anti-aliasing.
        # The player turned Upscaling to FSR 3 in the game's Graphics screen: the game's own anti-aliasing
        # comes with it, the value Battery saver had forced, and goes in all the same; otherwise the launcher
        # holds FSR 3 with SMAA and the next start refuses it.
        self.cfg.settings.update(battery_saver="on", present_effect="bilinear", forza_antialiasing="smaa",
                                 resolution="1080p")
        self.plan(write=True)
        self.assertEqual(Config(self.cfg.path).d["power"]["applied"]["forza_antialiasing"], "game")
        self.save_in_game(output="1080p", upscaler="fsr3_quality", anti_aliasing="integrated")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        saved = Config(self.cfg.path).settings
        self.assertEqual((saved["present_effect"], saved["fsr3_mode"], saved["forza_antialiasing"]),
                         ("fsr3", "quality", "game"))
        self.assertEqual(saved["frame_rate"], 60)   # the other values Battery saver forced stay left out
        self.assertEqual(saved["resolution_scale"], 2)
        self.cfg.settings["battery_saver"] = "off"
        self.assertTrue(any("AMD FSR 3 Quality" in n for n in self.plan().notes))
        self.cfg.settings["battery_saver"] = "on"
        self.plan()

    def test_in_game_saves_under_battery_saver_leave_the_launcher_able_to_start(self):
        # Every launcher Upscaling / Anti-aliasing pair the start accepts; Battery saver, VR, both or neither at
        # the last start; and every Save the game's Graphics screen can write (the pair changed, as a Save stores
        # it; a file of every row as 0.5.0 and earlier wrote it, the pair changed or not; Frame rate only), and a
        # hand-edited file's lone Upscaling or Anti-aliasing row: after the import the next start must be accepted
        # with Battery saver and without, the pair must be the one the screen showed when the player changed it,
        # and a pair the player did not change keeps the player's own values (what the last start forced is not
        # taken as a choice). Resolution 1080p, and for FSR Native AA also Default and 720p, which start with Game
        # MSAA and record it as forced (fsr3.native_aa_fallback, #1180). #1169.
        nvidia = "fh1_upscaler" in schema.BY_KEY   # DLSS and DLAA: Windows (the saver's start forced as on Linux)
        separate = ["smaa", "fsr3_native"] + (["dlaa"] if nvidia else [])
        upscalers = ["fsr3_quality", "fsr3_performance"] + (["quality", "dlss"] if nvidia else [])
        pairs = ([("off", aa) for aa in ["game", *separate]] +
                 [(u, "integrated") for u in upscalers + ["fsr3_native"] + (["dlaa"] if nvidia else [])])
        pair_keys = ("present_effect", "fsr3_mode", "fh1_upscaler", "forza_antialiasing")
        befores = []
        for effect in ("bilinear", "cas", "fsr", "fsr3"):
            for dl in (("off", "quality") if nvidia else ("off",)):
                for aa in ["game", *separate]:
                    if (effect == "fsr3" or dl != "off") and (aa != "game" or effect == "fsr3" and dl != "off"):
                        continue   # refused at start already, or both reconstructions at once
                    before = dict(present_effect=effect, fsr3_mode="quality", forza_antialiasing=aa)
                    if nvidia:
                        before["fh1_upscaler"] = dl
                    befores.append(before)

        def shown(start):
            """The Upscaling and Anti-aliasing rows the Graphics screen opens with (graphics_menu.cpp Snapshot)."""
            up = ("fsr3_" + start["fsr3_mode"] if start["present_effect"] == "fsr3" else
                  start.get("fh1_upscaler", "off"))
            return {"output": start["resolution"] or "720p", "upscaler": up, "frame_rate": str(start["frame_rate"]),
                    "anti_aliasing": "integrated" if up != "off" else start["forza_antialiasing"]}

        failures, checked = [], 0
        records = [(saver, vr) for saver in (False, True) for vr in (False, True)]
        starts = [(b, resolution, r) for b in befores for r in records
                  for resolution in ["1080p", *(["", "720p"] if b["forza_antialiasing"] == "fsr3_native" else [])]]
        for n, (before, resolution, (saver, vr)) in enumerate(starts):
            base = dict(before, resolution=resolution, fsr3_output_resolution="1440p", frame_rate=60,
                        resolution_scale=2)
            saver_values = power.overrides(base) if saver else {}
            # launcher.json's power record, as game.build_plan writes it: with FSR Native AA at Default or 720p
            # (Battery saver off) the game's own anti-aliasing too
            fallback = {"forza_antialiasing": "game"} if resolution != "1080p" and not saver else {}
            saver_record = {**saver_values, **fallback}
            vr_record = {"frame_rate": 72, "resolution_scale": 2} if vr else {}   # vr.forced_rows
            forced = {**saver_record, **vr_record}
            screen = shown({**base, **forced})
            saves = [("frame rate", {"frame_rate": screen["frame_rate"]}), ("frame rate", {"frame_rate": "120"})]
            for up, aa in pairs:
                if (up, aa) != (screen["upscaler"], screen["anti_aliasing"]):
                    saves.append(("pair", {"output": "1080p", "upscaler": up, "anti_aliasing": aa}))
                saves.append(("every row", {**screen, "upscaler": up, "anti_aliasing": aa, "vsync": "false",
                                            **({"resolution_scale": "1"} if saver else {})}))
            saves += [("hand-edited lone row", {"upscaler": up}) for up in ["off", *upscalers]]
            saves += [("hand-edited lone row", {"anti_aliasing": aa}) for aa in ["game", *separate]]
            for m, (kind, rows) in enumerate(saves):
                checked += 1
                root = Path(self.tmp.name) / f"sweep{n}-{m}"
                cfg = Config(root / "launcher.json")
                cfg.advanced["data_root"] = str(root / "home")
                cfg.online["mode"] = "offline"
                if nvidia:
                    cfg.gpu["vendor"] = gpu.NVIDIA
                cfg.settings.update(base)
                cfg.d["power"]["applied"] = saver_record or None
                cfg.d["vr"]["applied"] = vr_record or None
                (root / "home").mkdir(parents=True)
                (root / "home" / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": rows}))
                changes, _rejected = ingame.translate_partial({"version": 1, "settings": rows}, dict(cfg.settings))
                ingame.import_pending(cfg, lambda _: None)
                after = Config(cfg.path).settings
                what = (f"{before} at {resolution or 'Default'}, {'Battery saver' if saver else 'no Battery saver'}"
                        f"{', VR' if vr else ''}, {kind} {rows}")
                for mode in ("off", "on"):
                    cfg.settings["battery_saver"] = mode
                    try:
                        game.build_plan(cfg, self.install, write=False, log=lambda _t: None)
                    except RuntimeError as error:
                        failures.append(f"{what}: refused at Play, Battery saver {mode}: {error}")
                changed = any(k in rows and rows[k] != screen[k] for k in ("upscaler", "anti_aliasing"))
                if changed:
                    want = {k: v for k, v in {**base, **changes}.items() if k in pair_keys}
                    got = {k: after.get(k) for k in want}
                    if got != want:
                        failures.append(f"{what}: not what the screen showed: {got}, expected {want}")
                elif any(k in saver_record for k in pair_keys):
                    got = {k: after.get(k) for k in pair_keys if k in base}
                    want = {k: base[k] for k in got}
                    # Not covered (left as it is): FSR 3 runs as FSR 1 under Battery saver, which the screen
                    # shows as Upscaling Off; a file of every row (0.5.0 and earlier) stores that Off, and FSR 3
                    # goes off.
                    if before["present_effect"] == "fsr3" and rows.get("upscaler") == "off":
                        want["present_effect"] = "bilinear"
                    if got != want:
                        failures.append(f"{what}: the last start's value taken: {got}, expected {want}")
                if "frame_rate" in forced and rows.get("frame_rate") == screen["frame_rate"] and \
                        after["frame_rate"] != 60:
                    failures.append(f"{what}: the last start's {screen['frame_rate']} fps taken")
                if rows.get("frame_rate") == "120" and after["frame_rate"] != 120:
                    # another value than the forced one is the player's choice, also in that session
                    failures.append(f"{what}: the Save's 120 fps not taken in: {after['frame_rate']}")
        self.assertGreater(checked, 900)
        self.assertEqual(failures, [], "\n".join(failures[:40]))


class Setting(unittest.TestCase):
    def test_display_choice_on_linux_never_written_to_forza_toml(self):
        s = schema.BY_KEY["battery_saver"]
        self.assertEqual((s.group, s.section, s.kind, s.default, s.platform), ("Display", "Frame rate", "choice",
                                                                               "off", "linux"))
        self.assertEqual([c[0] for c in s.choices], ["off", "on", "auto"])
        self.assertIn("battery_saver", config.LAUNCHER_ONLY)


if __name__ == "__main__":
    unittest.main()
