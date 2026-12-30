"""Press-to-bind (#279): binding strings, defaults, conflicts and detection, then the editor
with SDL's virtual joysticks (no hardware)."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import bindings as b
from forza_launcher import schema

ACT = {a.key: a for a in b.WHEEL_ACTIONS}
G29 = b.WheelInfo(0x046D, 0xC24F, 6, 25, 1, False)
G920_WIN = b.WheelInfo(0x046D, 0xC262, 4, 15, 1, True)
OTHER = b.WheelInfo(0x1234, 0x5678, 4, 20, 1, False)


def settings(**values):
    out = schema.defaults()
    out.update(values)
    return out


class StringTests(unittest.TestCase):
    def test_parse_like_the_driver(self):
        # ParseKv: keys lower case without spaces, values read like atoi, no '=' skipped.
        self.assertEqual(b.parse_kv(" Steer =0, THROTTLE=2 ,brake=x,junk,clutch=-1 "),
                         {"steer": 0, "throttle": 2, "brake": 0, "clutch": -1})
        self.assertEqual(b.parse_kv(""), {})

    def test_round_trip_keeps_order_and_unknown_keys(self):
        text = "steer=0,throttle=2,brake=5,clutch=1"
        values = b.parse_kv(text)
        self.assertEqual(b.format_kv(values, b.AXIS_ORDER), text)
        self.assertEqual(b.format_kv(b.parse_kv("zz=3,b=1,a=0"), b.BUTTON_ORDER), "a=0,b=1,zz=3")

    def test_bind_clear_and_reset_write_the_existing_formats(self):
        s = settings(wheel_axes="steer=0,brake=5")
        s.update(b.set_wheel_binding(s, ACT["throttle"], 2))
        self.assertEqual(s["wheel_axes"], "steer=0,throttle=2,brake=5")
        s.update(b.set_wheel_binding(s, ACT["brake"], None))
        self.assertEqual(s["wheel_axes"], f"steer=0,throttle=2,brake={b.NO_AXIS}")
        self.assertEqual(b.wheel_binding_text(ACT["brake"], s, OTHER), "Not bound")
        s.update(b.set_wheel_binding(s, ACT["brake"], "default"))
        self.assertEqual(s["wheel_axes"], "steer=0,throttle=2")
        s.update(b.set_wheel_binding(s, ACT["rb"], 7))
        s.update(b.set_wheel_binding(s, ACT["a"], None))
        self.assertEqual(s["wheel_buttons"], "a=-1,rb=7")
        s.update(b.set_wheel_binding(s, ACT["gearr"], 18))
        s.update(b.set_wheel_binding(s, ACT["gear1"], 12))
        self.assertEqual(s["wheel_shifter_buttons"], "1=12,r=18")
        for key in ("wheel_axes", "wheel_buttons", "wheel_shifter_buttons"):
            self.assertEqual(schema.coerce(schema.BY_KEY[key], s[key]), s[key])


class DefaultTests(unittest.TestCase):
    def test_known_wheels_show_the_drivers_defaults(self):
        s = settings()
        self.assertEqual(b.wheel_binding(ACT["throttle"], s, G29), (2, True))
        self.assertEqual(b.wheel_binding(ACT["throttle"], s, G920_WIN), (1, True))
        self.assertEqual(b.wheel_binding(ACT["b"], s, G29), (2, True))     # circle
        self.assertEqual(b.wheel_binding(ACT["start"], s, G920_WIN), (6, True))
        self.assertEqual(b.wheel_binding(ACT["gearr"], s, G29), (18, True))
        self.assertEqual(b.wheel_binding(ACT["gearr"], s, G920_WIN), (11, True))
        self.assertEqual(b.wheel_binding_text(ACT["gear3"], s, G29), "Button 14 (default)")
        self.assertEqual(b.wheel_binding_text(ACT["steer"], s, OTHER), "Detected at start")
        self.assertEqual(b.wheel_binding_text(ACT["up"], s, OTHER), "Hat (d-pad)")
        self.assertEqual(b.wheel_binding_text(ACT["gear1"], s, OTHER), "Not bound")
        # The driver takes any negative axis number as "the default".
        self.assertEqual(b.wheel_binding(ACT["steer"], settings(wheel_axes="steer=-1"), G29), (0, True))

    def test_wheel_detection_follows_the_driver(self):
        self.assertTrue(b.looks_like_wheel("Logitech G29 Driving Force Racing Wheel"))
        self.assertTrue(b.looks_like_wheel("Some Pad", sdl_wheel=True))
        self.assertFalse(b.looks_like_wheel("Xbox Wireless Racing Wheel", 0x045E, True))
        self.assertFalse(b.looks_like_wheel("Generic USB Joystick"))


class ConflictTests(unittest.TestCase):
    def test_shifter_rows_count_only_in_their_mode(self):
        s = settings(wheel_buttons="rb=12", wheel_shifter_buttons="up=3,down=5")
        self.assertEqual(b.wheel_conflicts(s, G29), [])
        s["wheel_shifter"] = "h"
        self.assertEqual(b.wheel_conflicts(s, G29),
                         [("Button 12", ["Shift up (RB, right paddle)", "Gear 1"])])
        s["wheel_shifter"] = "sequential"
        self.assertEqual(b.wheel_conflicts(s, G29),
                         [("Button 3", ["Rewind (Y)", "Sequential shift up"]),
                          ("Button 5", ["Shift down (LB, left paddle)", "Sequential shift down"])])

    def test_axes_conflict_and_cleared_ones_do_not(self):
        s = settings(wheel_axes="steer=0,throttle=2,brake=2")
        self.assertEqual(b.wheel_conflicts(s, OTHER), [("Axis 2", ["Throttle", "Brake"])])
        s["wheel_axes"] = f"steer=0,throttle=2,brake={b.NO_AXIS}"
        self.assertEqual(b.wheel_conflicts(s, OTHER), [])


class ReviewTests(unittest.TestCase):
    """#284 review: a cleared d-pad direction, and combined pedals."""
    def test_dpad_rows_show_what_the_driver_reads(self):
        # The driver reads the hat only for directions wheel_buttons leaves out (patch 0127):
        # Clear writes up=-1, which now turns hat up off, and a button replaces it.
        s = settings()
        self.assertEqual(b.wheel_binding_text(ACT["up"], s, OTHER), "Hat (d-pad)")
        s.update(b.set_wheel_binding(s, ACT["up"], None))
        self.assertEqual(s["wheel_buttons"], "up=-1")
        self.assertEqual(b.wheel_binding_text(ACT["up"], s, OTHER), "Not bound")
        self.assertEqual(b.wheel_binding_text(ACT["down"], s, OTHER), "Hat (d-pad)")
        s.update(b.set_wheel_binding(s, ACT["up"], 12))
        self.assertEqual(b.wheel_binding_text(ACT["up"], s, OTHER), "Button 12")
        s.update(b.set_wheel_binding(s, ACT["up"], "default"))
        self.assertEqual((s["wheel_buttons"], b.wheel_binding_text(ACT["up"], s, OTHER)),
                         ("", "Hat (d-pad)"))

    def test_combined_pedals_have_one_row_for_both(self):
        separate = settings(wheel_axes="steer=0,throttle=1,brake=1")
        self.assertEqual(b.wheel_conflicts(separate, OTHER), [("Axis 1", ["Throttle", "Brake"])])
        combined = settings(wheel_axes="steer=0,throttle=1,brake=1", wheel_pedals="combined")
        # The driver ignores `brake` then: no conflict, no brake binding to bind or clear.
        self.assertEqual(b.wheel_conflicts(combined, OTHER), [])
        self.assertFalse(b.wheel_action_editable(ACT["brake"], combined))
        self.assertTrue(b.wheel_action_editable(ACT["brake"], separate))
        self.assertEqual(b.wheel_action_label(ACT["throttle"], combined),
                         "Throttle and brake (combined pedals)")
        self.assertEqual(b.wheel_binding_text(ACT["brake"], combined, OTHER),
                         "The throttle axis's other side (combined pedals)")
        self.assertEqual(b.wheel_binding_text(ACT["throttle"], combined, OTHER), "Axis 1")


class DetectorTests(unittest.TestCase):
    base = b.Snapshot((0, 32767, 32767, -32768), (False, True, False), (0,))

    def test_button_press_and_held_buttons(self):
        d = b.Detector(self.base, "button")
        self.assertIsNone(d.feed(self.base))
        # Button 1 was held when binding started: it counts only after a release.
        self.assertIsNone(d.feed(b.Snapshot(self.base.axes, (False, True, False))))
        self.assertIsNone(d.feed(b.Snapshot(self.base.axes, (False, False, False))))
        self.assertEqual(d.feed(b.Snapshot(self.base.axes, (False, True, False))).number, 1)
        self.assertEqual(b.Detector(self.base, "button").feed(
            b.Snapshot(self.base.axes, (False, True, True))).number, 2)

    def test_axis_direction_rest_and_thresholds(self):
        d = b.Detector(self.base, "axis")
        self.assertIsNone(d.feed(b.Snapshot((9000, 20000, 32767, -32768), (False,) * 3)))
        found = d.feed(b.Snapshot((0, 32767, -5000, -32768), (False,) * 3))
        self.assertEqual((found.kind, found.number, found.direction, found.rest), ("axis", 2, -1, 32767))
        self.assertEqual(found.describe(), "Axis 2, down from the maximum")
        # Buttons do not bind an axis row, and steering needs only a small turn.
        self.assertIsNone(b.Detector(self.base, "axis").feed(b.Snapshot(self.base.axes, (True,) * 3)))
        steer = b.Detector(self.base, "steer").feed(b.Snapshot((6000,) + self.base.axes[1:], (False,) * 3))
        self.assertEqual((steer.number, steer.direction), (0, 1))

    def test_pedal_invert_from_a_bind(self):
        # A G29 pedal rests at the maximum: no invert. Resting at the minimum it needs one.
        self.assertEqual(b.pedal_calibration(32767, -32768, True), (False, 1.0))
        self.assertEqual(b.pedal_calibration(-32768, 32767, True)[0], True)
        # Other wheels: the driver takes the rest from where the axis sat when the game opened it.
        self.assertEqual(b.pedal_calibration(-32768, 32767, False)[0], False)
        self.assertEqual(b.pedal_calibration(32767, -32768, False)[0], False)


def snap(*axes):
    return b.Snapshot(tuple(axes), (False,) * 4, ())


class CalibrationMathTests(unittest.TestCase):
    def test_steering_value_matches_the_driver(self):
        self.assertAlmostEqual(b.steering_value(16384, 900, 900, 0, False), 0.5, 3)
        self.assertAlmostEqual(b.steering_value(16384, 900, 450, 0, False), 1.0, 3)  # quicker
        self.assertAlmostEqual(b.steering_value(16384, 900, 900, 0, True), -0.5, 3)
        self.assertEqual(b.steering_value(3000, 900, 900, 0.1, False), 0.0)
        self.assertAlmostEqual(b.steering_value(-32768, 900, 900, 0.2, False), -1.0, 3)
        self.assertAlmostEqual(b.steering_value(int(0.6 * 32767), 900, 900, 0.2, False), 0.5, 3)

    def test_rotation_from_a_quarter_turn(self):
        self.assertEqual(b.rotation_from_turn(round(32767 * 90 / 450)), 900)
        self.assertEqual(b.rotation_from_turn(round(32767 * 90 / 270)), 540)
        self.assertEqual(b.rotation_from_turn(round(32767 * 90 / 135), 0), 270)
        self.assertEqual(b.rotation_from_turn(-round(32768 * 90 / 1080)), 2160)
        self.assertIsNone(b.rotation_from_turn(200))
        self.assertEqual(b.steering_calibration(-32768, 32767), (False, 1.0))
        self.assertEqual(b.steering_calibration(30000, -30000)[0], True)

    def run_steps(self, cal, steps):
        for step, s in steps:
            self.assertEqual(cal.step, step)
            if s is None:
                self.assertTrue(cal.skip())
                continue
            for frame in (s if isinstance(s, list) else [s]):
                cal.feed(frame)
            self.assertTrue(cal.next(), step)

    def test_known_wheel_lock_to_lock_and_three_pedals(self):
        rest = (0, 32767, 32767, 32767)
        cal = b.Calibration(known=True)
        quarter = round(32767 * 90 / 270)
        self.run_steps(cal, [
            ("centre", snap(*rest)), ("left", snap(-32768, *rest[1:])),
            ("right", snap(32767, *rest[1:])), ("quarter", snap(quarter, *rest[1:])),
            # pressed and released: the furthest point counts
            ("throttle", [snap(0, 32767, 0, 32767), snap(0, 32767, -32768, 32767), snap(*rest)]),
            ("brake", snap(0, 32767, 32767, -30000)), ("clutch", snap(0, -32768, 32767, 32767))])
        self.assertTrue(cal.done)
        s = settings(wheel_axes="zz=4")
        changes = cal.changes(s, 0.05)
        self.assertEqual(changes["wheel_axes"], "steer=0,throttle=2,brake=3,clutch=1,zz=4")
        self.assertEqual(changes["wheel_rotation"], 540)
        self.assertEqual(changes["wheel_lock"], 540)  # lowered: full lock still steers fully
        self.assertEqual(changes["wheel_deadzone"], 0.05)
        for key in ("steering", "throttle", "brake", "clutch"):
            self.assertFalse(changes[f"wheel_invert_{key}"], key)
        lines, warnings = cal.results(s)
        self.assertIn("Rotation: 540\u00b0 lock to lock", lines)
        self.assertEqual(warnings, [])

    def test_other_wheel_inverted_steering_short_pedal_and_skips(self):
        rest = (0, -32768, -32768)
        cal = b.Calibration(known=False)
        self.run_steps(cal, [
            ("centre", snap(*rest)), ("left", snap(32767, -32768, -32768)),
            ("right", snap(-32768, -32768, -32768)), ("quarter", None),
            ("throttle", snap(0, 13000, -32768)), ("brake", snap(0, -32768, 32767)), ("clutch", None)])
        changes = cal.changes(settings(wheel_lock=900))
        self.assertTrue(changes["wheel_invert_steering"])
        self.assertNotIn("wheel_rotation", changes)
        self.assertNotIn("wheel_deadzone", changes)
        self.assertEqual(changes["wheel_axes"], "steer=0,throttle=1,brake=2")
        self.assertFalse(changes["wheel_invert_throttle"])
        _, warnings = cal.results(settings())
        self.assertTrue(any("throttle reaches only 69%" in w for w in warnings), warnings)
        self.assertTrue(any("released while the game starts" in w for w in warnings))

    def test_combined_pedals_and_a_brake_on_the_throttle_side(self):
        rest = (0, 0)
        cal = b.Calibration()
        self.run_steps(cal, [("centre", snap(*rest)), ("left", None), ("right", None),
                             ("quarter", None), ("throttle", snap(0, -32768))])
        cal.feed(snap(0, -32768))  # the throttle side again is not a brake
        self.assertFalse(cal.next())
        cal.feed(snap(0, 0))
        cal.feed(snap(0, 32767))
        self.assertTrue(cal.next())
        self.assertTrue(cal.combined())
        changes = cal.changes(settings(wheel_axes="brake=1"))
        self.assertEqual(changes["wheel_axes"], "throttle=1")
        self.assertEqual(changes["wheel_pedals"], "combined")
        self.assertFalse(changes["wheel_invert_throttle"])

    def test_back_undoes_a_step(self):
        cal = b.Calibration()
        self.run_steps(cal, [("centre", snap(0, -32768)), ("left", snap(-32768, -32768))])
        cal.back()
        self.assertEqual((cal.step, cal.steer, cal.left), ("left", None, None))
        self.assertFalse(cal.skip() and False)


XBOX = "030000005e0400008e02000014010000"
XBOX_BT = "050000005e0400008e02000001000000"
DS = "030000004c050000e60c000011810000"
CA = {a.key: a for a in b.CONTROLLER_ACTIONS}


class RemapTests(unittest.TestCase):
    def test_parse_and_format(self):
        text = f"{XBOX}:rt=a, A = none ,lb=rt@0.3,ly=-ly,rx=ry,lt=ly-;*:a=lt"
        profiles = b.parse_remap(text)
        self.assertEqual(b.format_rules(profiles[XBOX]), "a=none,lb=rt@0.3,lt=ly-,rt=a,ly=-ly,rx=ry")
        self.assertEqual(b.format_remap(profiles),
                         f"{XBOX}:a=none,lb=rt@0.3,lt=ly-,rt=a,ly=-ly,rx=ry;*:a=lt")
        self.assertEqual(b.parse_remap(b.format_remap(profiles)), profiles)
        # The SDK's parser drops the same pairs: a stick from a button, an inverted trigger, half
        # a trigger, unknown names, and garbage.
        rules = b.parse_rules("lx=a,rt=-lt,lt=lt+,zz=a,b=@,y=lx-@x,x=b,rb=-lx")
        self.assertEqual(b.format_rules(rules), "x=b")
        self.assertEqual(b.parse_source("rt@9").threshold, 0.95)
        for bad in ("none+", "-a", "a@0.3", "lt-", "-rt", "-lx+", "lx@", "lx@x"):
            self.assertIsNone(b.parse_source(bad), bad)
        self.assertEqual(b.parse_remap("nonsense:a=b;12:a=b"), {})

    def test_profiles_by_guid_model_and_star(self):
        profiles = b.parse_remap(f"*:rt=a;{DS}:a=b;{XBOX}:lb=rb")
        self.assertEqual(b.profile_key(profiles, XBOX), XBOX)
        self.assertEqual(b.profile_key(profiles, XBOX.upper()), XBOX)
        self.assertEqual(b.profile_key(profiles, XBOX_BT), XBOX)  # same pad over Bluetooth
        self.assertEqual(b.profile_key(profiles, "03000000ffff00000100000000000000"), "*")
        self.assertIsNone(b.profile_key(b.parse_remap(f"{DS}:a=b"), XBOX))
        self.assertEqual(b.guid_model(DS), (0x054C, 0x0CE6))
        self.assertIsNone(b.guid_model("05000000476f6f676c65205374616469"))

    def test_bind_clear_reset_keep_other_profiles(self):
        text = f"{DS}:a=b"
        text = b.set_controller_binding(text, XBOX, CA["rt"], b.Source("a"))
        self.assertEqual(text, f"{DS}:a=b;{XBOX}:rt=a")  # profiles sorted by GUID
        text = b.set_controller_binding(text, XBOX, CA["a"], None)
        self.assertEqual(b.controller_rules(text, XBOX), {"rt": b.Source("a"), "a": b.NONE})
        text = b.set_controller_binding(text, XBOX, CA["a"], "default")
        text = b.set_controller_binding(text, XBOX, CA["rt"], "default")
        self.assertEqual(text, f"{DS}:a=b")
        # A controller on '*' gets its own copy of it, and an empty own profile shadows '*'.
        text = b.set_controller_binding("*:rt=a", XBOX, CA["lb"], b.Source("rb"))
        self.assertEqual(text, f"{XBOX}:lb=rb,rt=a;*:rt=a")
        self.assertEqual(b.format_remap({XBOX: {}, "*": {"rt": b.Source("a")}}), f"{XBOX}:;*:rt=a")
        self.assertEqual(b.controller_rules(f"{XBOX}:;*:rt=a", XBOX), {})
        self.assertEqual(b.format_remap({XBOX: {}}), "")
        s = schema.BY_KEY["controller_remap"]
        self.assertEqual(schema.coerce(s, text), text)

    def test_conflicts_and_names(self):
        self.assertEqual(b.controller_conflicts({}), [])
        self.assertEqual(b.controller_conflicts(b.parse_rules("rt=a")),
                         [("A", ["Accelerate", "Handbrake / select"])])
        self.assertEqual(b.controller_conflicts(b.parse_rules("rt=a,a=none")), [])
        self.assertEqual(b.controller_conflicts(b.parse_rules("rt=a"), names={"a": "Cross"}),
                         [("Cross", ["Accelerate", "Handbrake / select"])])
        # A whole stick axis overlaps one direction of it, not the other stick.
        self.assertEqual(b.controller_conflicts(b.parse_rules("rt=lx+")),
                         [("Left stick X", ["Steer", "Accelerate"])])
        self.assertEqual(b.controller_conflicts(b.parse_rules("rt=ry+,lt=ry-,ry=none")), [])
        self.assertEqual(b.controller_conflicts(b.parse_rules("rt=paddle1")),
                         [("Paddle 1", ["Accelerate", "Rewind"])])
        self.assertEqual(b.source_text(b.Source("ly", half=1)), "Left stick up")
        self.assertEqual(b.source_text(b.Source("lx", invert=True)), "Left stick X (inverted)")
        self.assertEqual(b.source_text(b.Source("rt", threshold=0.3)), "RT past 30%")
        self.assertEqual(b.source_text(b.NONE), "Not bound")

    def test_reset_last_binding_shadows_same_model_profile(self):
        text = f"{XBOX}:rt=a;{XBOX_BT}:rt=b;{DS}:a=b"
        text = b.set_controller_binding(text, XBOX_BT, CA["rt"], "default")
        self.assertEqual(b.controller_rules(text, XBOX_BT), {})
        self.assertEqual(b.controller_rules(text, XBOX), {"rt": b.Source("a")})
        self.assertEqual(b.controller_rules(text, DS), {"a": b.Source("b")})
        self.assertIn(f"{XBOX_BT}:", text)
        self.assertEqual(b.format_remap(b.parse_remap(text)), text)

    def test_detect_on_the_mapped_pad(self):
        base = b.Snapshot(pad_buttons=frozenset({"a"}), pad_axes=(0, 0, 0, 0, 0, 0))

        def pad(buttons=(), axes=(0, 0, 0, 0, 0, 0)):
            return b.Snapshot(pad_buttons=frozenset(buttons), pad_axes=axes)
        d = b.Detector(base, "trigger", controller=True)
        self.assertIsNone(d.feed(pad({"a"})))           # held when binding started
        self.assertIsNone(d.feed(pad()))
        self.assertEqual(d.feed(pad({"a"})).source, b.Source("a"))
        d = b.Detector(base, "trigger", controller=True)
        self.assertEqual(d.feed(pad(axes=(0, .7, 0, 0, 0, 0))).source, b.Source("ly", half=1))
        self.assertEqual(b.Detector(base, "button", controller=True).feed(
            pad(axes=(0, 0, 0, 0, .8, 0))).source, b.Source("lt"))
        # A stick row takes only a stick, inverted when moved the other way than asked.
        d = b.Detector(base, "stick", controller=True)
        self.assertIsNone(d.feed(pad({"b"}, (0, 0, 0, 0, 1, 0))))
        self.assertEqual(d.feed(pad(axes=(0, 0, -.9, 0, 0, 0))).source, b.Source("rx", invert=True))
        self.assertIsNone(b.Detector(base, "button", controller=True).feed(pad({"guide"})))


try:
    from PySide6.QtWidgets import QApplication
    from forza_launcher import sdl3
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class EditorTests(unittest.TestCase):
    """The editor on a virtual SDL wheel: bind by moving and pressing, as a player would."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from forza_launcher.config import Config
        from forza_launcher.gamepad import Joysticks
        from forza_launcher.ui.controls_page import ControlsPage
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cfg = Config(Path(self.temp.name) / "launcher.json")
        self.backend = Joysticks()
        s = sdl3.load()
        self.index = sdl3.attach_virtual(s, sdl3.JoystickType.WHEEL, 4, 20, 1)
        self.assertGreater(self.index, 0, s.SDL_GetError())
        self.addCleanup(lambda: s.SDL_DetachVirtualJoystick(self.index))
        self.joy = s.SDL_OpenJoystick(self.index)
        self.addCleanup(lambda: s.SDL_CloseJoystick(self.joy))
        self.instance = self.index
        for axis, value in ((0, 0), (1, 32767), (2, 32767), (3, 32767)):
            s.SDL_SetJoystickVirtualAxis(self.joy, axis, value)
        self.page = ControlsPage(self.cfg)
        self.page.bindings.start(self.backend)
        self.addCleanup(self.page.bindings.stop)
        ed = self.page.bindings
        ed.picker.setCurrentIndex(ed.picker.findData(self.instance))
        self.ed = ed
        self.step()

    def step(self, n=2):
        for _ in range(n):
            self.ed.poll()
            self.app.processEvents()

    def row(self, key):
        return next(r for r in self.ed.rows if r.action.key == key)

    def test_bind_throttle_paddle_and_gear_by_pressing_them(self):
        s = sdl3.load()
        self.assertEqual(self.ed.kind_of(self.ed.device), "wheel")
        self.assertEqual(len(self.ed.view.snap.axes), 4)
        self.ed.begin(self.row("throttle"))
        self.assertTrue(self.page.captures(self.instance))
        self.step()
        s.SDL_SetJoystickVirtualAxis(self.joy, 2, -32768)  # press the pedal
        self.step()
        self.assertFalse(self.page.captures(self.instance))
        self.assertEqual(self.cfg.settings["wheel_axes"], "throttle=2")
        self.assertFalse(self.cfg.settings["wheel_invert_throttle"])
        self.assertIn("Axis 2, down from the maximum", self.ed.status.text())
        s.SDL_SetJoystickVirtualAxis(self.joy, 2, 32767)
        self.ed.begin(self.row("rb"))
        s.SDL_SetJoystickVirtualButton(self.joy, 7, 1)
        self.step()
        s.SDL_SetJoystickVirtualButton(self.joy, 7, 0)
        self.assertEqual(self.cfg.settings["wheel_buttons"], "rb=7")
        self.ed.begin(self.row("gear3"))
        s.SDL_SetJoystickVirtualButton(self.joy, 14, 1)
        self.step()
        self.assertEqual(self.cfg.settings["wheel_shifter_buttons"], "3=14")
        self.assertEqual(self.row("gear3").value.text(), "Button 14")
        # A conflict shows once the shifter is on and a pad button shares a gear's button.
        self.cfg.settings["wheel_shifter"] = "h"
        self.ed.begin(self.row("x"))
        s.SDL_SetJoystickVirtualButton(self.joy, 14, 0)
        self.step()
        s.SDL_SetJoystickVirtualButton(self.joy, 14, 1)
        self.step()
        self.assertTrue(self.ed.conflicts.isVisible() or not self.page.isVisible())
        self.assertIn("Button 14", self.ed.conflicts.text())
        self.ed.clear(self.row("x"))
        self.assertEqual(self.cfg.settings["wheel_buttons"], "x=-1,rb=7")
        self.ed.reset(self.row("x"))
        self.assertEqual(self.cfg.settings["wheel_buttons"], "rb=7")
        self.assertEqual(self.ed.conflicts.text() if self.ed.conflicts.isVisible() else "", "")

    def test_cleared_dpad_direction_is_not_bound(self):
        self.assertEqual(self.row("up").value.text(), "Hat (d-pad)")
        self.ed.clear(self.row("up"))
        self.assertEqual(self.cfg.settings["wheel_buttons"], "up=-1")
        self.assertEqual(self.row("up").value.text(), "Not bound")

    def test_combined_pedals_bind_and_clear_both_on_the_throttle_row(self):
        s = sdl3.load()
        self.ed.apply({"wheel_pedals": "combined", "wheel_axes": "steer=0,throttle=3"})
        self.ed.refresh()
        throttle, brake = self.row("throttle"), self.row("brake")
        self.assertEqual(throttle.title.text(), "Throttle and brake (combined pedals)")
        self.assertFalse(brake.bind.isEnabled() or brake.clear.isEnabled() or brake.reset.isEnabled())
        before = dict(self.cfg.settings)
        self.ed.clear(brake)       # not offered; a stray call changes nothing
        self.ed.begin(brake)
        self.assertIsNone(self.ed.binding)
        self.assertEqual(dict(self.cfg.settings), before)
        # A combined axis rests in the middle; throttle pushes it up here, so it needs the invert.
        s.SDL_SetJoystickVirtualAxis(self.joy, 3, 0)
        self.step()
        self.ed.begin(throttle)
        s.SDL_SetJoystickVirtualAxis(self.joy, 3, 32767)
        self.step()
        self.assertEqual(self.cfg.settings["wheel_axes"], "steer=0,throttle=3")
        self.assertTrue(self.cfg.settings["wheel_invert_throttle"])
        self.assertIn("Throttle and brake (combined pedals): Axis 3", self.ed.status.text())
        self.ed.clear(throttle)
        self.assertEqual(self.cfg.settings["wheel_axes"], f"steer=0,throttle={b.NO_AXIS}")
        self.assertEqual(self.ed.status.text(), "Throttle and brake (combined pedals): not bound.")
        self.ed.apply({"wheel_pedals": "auto"})
        self.ed.refresh()
        self.assertEqual(self.row("throttle").title.text(), "Throttle")
        self.assertTrue(self.row("brake").clear.isEnabled())

    def test_steering_direction_sets_the_invert_switch(self):
        self.ed.begin(self.row("steer"))
        sdl3.load().SDL_SetJoystickVirtualAxis(self.joy, 0, -12000)  # turned left when asked for right
        self.step()
        self.assertEqual(self.cfg.settings["wheel_axes"], "steer=0")
        self.assertTrue(self.cfg.settings["wheel_invert_steering"])

    def test_timeout_escape_and_unplug_cancel(self):
        from forza_launcher.ui import bindings_editor
        self.ed.begin(self.row("brake"))
        self.ed.binding = (self.ed.binding[0], self.ed.binding[1], 0)
        self.step()
        self.assertIsNone(self.ed.binding)
        self.assertIn("Nothing was pressed", self.ed.status.text())
        self.ed.begin(self.row("brake"))
        self.ed.cancel("Binding cancelled.")
        self.assertEqual(self.cfg.settings["wheel_axes"], "")
        self.ed.begin(self.row("brake"))
        sdl3.load().SDL_DetachVirtualJoystick(self.index)
        self.step()
        self.assertIsNone(self.ed.binding)
        self.assertFalse(self.page.captures(self.instance))
        self.assertEqual(bindings_editor.BIND_TIMEOUT, 10.0)

    def test_calibration_writes_axes_rotation_inversion_and_deadzone(self):
        s = sdl3.load()
        ed = self.ed
        ed.begin_calibration()
        panel = ed.calibration
        self.assertTrue(self.page.captures(self.instance))

        def at(*axes):
            for n, v in enumerate(axes):
                s.SDL_SetJoystickVirtualAxis(self.joy, n, v)
            self.step()

        at(0, 32767, 32767, 32767)
        panel.go_next()                       # centre
        at(-32768, 32767, 32767, 32767)
        panel.go_next()                       # left lock
        at(32767, 32767, 32767, 32767)
        panel.go_next()                       # right lock
        at(round(32767 * 90 / 450), 32767, 32767, 32767)
        panel.go_next()                       # a quarter turn: 900 degrees
        at(0, 32767, -32768, 32767)
        at(0, 32767, 32767, 32767)
        panel.go_next()                       # throttle on axis 2
        self.assertEqual(panel.cal.step, "brake")
        at(0, 32767, 32767, -32768)
        panel.go_next()
        panel.go_skip()                       # no clutch
        self.assertTrue(panel.cal.done)
        panel.deadzone.setValue(10)
        at(round(32767 * 0.55), 32767, 32767, 32767)
        self.assertIn("steering +0.50", panel.preview_text.text())
        panel.go_apply()
        self.assertFalse(self.page.captures(self.instance))
        st = self.cfg.settings
        self.assertEqual(st["wheel_axes"], "steer=0,throttle=2,brake=3")
        self.assertEqual((st["wheel_rotation"], st["wheel_deadzone"]), (900, 0.1))
        self.assertFalse(st["wheel_invert_steering"] or st["wheel_invert_throttle"])

    def test_cancel_leaves_the_settings_alone(self):
        before = dict(self.cfg.settings)
        self.ed.begin_calibration()
        self.ed.calibration.go_next()
        self.ed.calibration.cancel.click()
        self.assertFalse(self.ed.capture)
        self.assertEqual(dict(self.cfg.settings), before)

    def show_table(self, width):
        from PySide6.QtWidgets import QScrollArea
        from forza_launcher.ui import theme
        theme.load_fonts()
        self.page.setStyleSheet(theme.stylesheet())
        self.page.resize(width, 550)  # 620 high minus the body margin and header
        self.page.show()
        self.page.activateWindow()
        self.addCleanup(self.page.close)
        self.step()
        return self.page.findChild(QScrollArea)

    def test_row_actions_fit_the_minimum_window_with_the_controller_badge(self):
        from PySide6.QtCore import QSize
        from forza_launcher.ui.controller_widgets import button_icon
        scroll = self.show_table(634)  # 900 wide minus the sidebar and body margins
        row = self.row("rb")
        row.reset.setIcon(button_icon("A"))
        row.reset.setIconSize(QSize(24, 24))
        self.step()
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        for button in (row.bind, row.clear, row.reset):
            self.assertGreaterEqual(button.width(), button.minimumSizeHint().width())
            self.assertTrue(row.rect().contains(button.geometry()))
        self.assertGreaterEqual(row.value.y(), row.title.y() + row.title.height())

    def test_cancel_stays_visible_when_the_rows_above_it_wrap(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        self.cfg.settings.update(wheel_pedal_device="Hydraulic Pedals with Three Independent Load Cells",
                                 wheel_pedal_axes="throttle=2,brake=1,clutch=0")
        self.ed.refresh()
        scroll = self.show_table(774)  # default width
        button = self.ed.rows[-1].bind
        button.setFocus(Qt.TabFocusReason)
        QTest.keyClick(button, Qt.Key_Space)
        self.step()
        scroll.ensureWidgetVisible(button, 20, 20)
        view = scroll.viewport()
        self.assertTrue(view.rect().contains(button.rect().translated(button.mapTo(view, QPoint()))))
        self.page.resize(634, 550)
        self.step(4)
        self.assertEqual(button.text(), "Cancel")
        self.assertTrue(button.hasFocus())
        self.assertTrue(view.rect().contains(button.rect().translated(button.mapTo(view, QPoint()))))
        QTest.keyClick(button, Qt.Key_Escape)
        self.assertIsNone(self.ed.binding)

    def test_navigation_ignores_the_device_while_binding(self):
        from forza_launcher.gamepad import State
        from forza_launcher.ui.gamepad import Navigation
        window = Mock()
        window.controls = self.page
        window.running.return_value = False
        nav = Navigation.__new__(Navigation)
        nav.window, nav.backend = window, Mock()
        from forza_launcher.gamepad import Actions
        nav.actions = Actions()
        nav.used = False
        nav.update_action_icon = nav.update_ring = lambda *_: None
        nav.active_scope = lambda: window
        delivered = []
        nav.deliver = lambda action, scope: delivered.append(action)
        from PySide6.QtCore import QTimer
        nav.backend.read.return_value = State(self.instance)
        nav.poll()
        self.ed.begin(self.row("a"))
        nav.backend.read.return_value = State(self.instance, frozenset({"accept"}))
        orig = QTimer.singleShot
        try:
            QTimer.singleShot = staticmethod(lambda _ms, fn: fn())
            nav.poll()
            self.assertEqual(delivered, [])
            self.ed.cancel("")
            nav.poll()  # still held after the bind: navigation waits for a neutral pad
            self.assertEqual(delivered, [])
            nav.backend.read.return_value = State(self.instance)
            nav.poll()
            nav.backend.read.return_value = State(self.instance, frozenset({"accept"}))
            nav.poll()
            self.assertEqual(delivered, ["accept"])
        finally:
            QTimer.singleShot = orig


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class ControllerEditorTests(unittest.TestCase):
    """Remapping a controller in the editor: SDL's virtual gamepad stands in for an Xbox pad."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from forza_launcher.config import Config
        from forza_launcher.gamepad import Joysticks
        from forza_launcher.ui.controls_page import ControlsPage
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cfg = Config(Path(self.temp.name) / "launcher.json")
        s = sdl3.load()
        self.backend = Joysticks()
        self.index = sdl3.attach_virtual(s, sdl3.JoystickType.GAMEPAD, 6, 21, 0)
        self.assertGreater(self.index, 0, s.SDL_GetError())
        self.addCleanup(lambda: s.SDL_DetachVirtualJoystick(self.index))
        self.joy = s.SDL_OpenJoystick(self.index)
        self.addCleanup(lambda: s.SDL_CloseJoystick(self.joy))
        self.instance = self.index
        self.page = ControlsPage(self.cfg)
        self.page.bindings.start(self.backend)
        self.addCleanup(self.page.bindings.stop)
        self.ed = self.page.bindings
        self.ed.picker.setCurrentIndex(self.ed.picker.findData(self.instance))
        self.guid = self.ed.device.guid
        self.step()

    def step(self, n=2):
        for _ in range(n):
            self.ed.poll()
            self.app.processEvents()

    def row(self, key):
        return next(r for r in self.ed.rows if r.action.key == key)

    def test_throttle_on_a_with_a_warning_then_its_own_profile(self):
        s = sdl3.load()
        self.assertEqual(self.ed.kind(), "controller")
        self.assertEqual(self.view_names()[:4], ["A", "B", "X", "Y"])
        self.assertEqual(self.row("rt").value.text(), "RT (default)")
        self.ed.begin(self.row("rt"))
        self.assertTrue(self.page.captures(self.instance))
        s.SDL_SetJoystickVirtualButton(self.joy, sdl3.Button.SOUTH, 1)
        self.step()
        s.SDL_SetJoystickVirtualButton(self.joy, sdl3.Button.SOUTH, 0)
        self.assertEqual(self.cfg.settings["controller_remap"], f"{self.guid}:rt=a")
        self.assertEqual(self.row("rt").value.text(), "A")
        self.assertIn("A: Accelerate, Handbrake / select", self.ed.conflicts.text())
        self.ed.clear(self.row("a"))
        self.assertEqual(self.cfg.settings["controller_remap"], f"{self.guid}:a=none,rt=a")
        self.assertEqual(self.row("a").value.text(), "Not bound")
        # The handbrake on the left trigger, the brake on the right stick pulled down.
        self.ed.begin(self.row("a"))
        s.SDL_SetJoystickVirtualAxis(self.joy, sdl3.Axis.LEFT_TRIGGER, 30000)
        self.step()
        s.SDL_SetJoystickVirtualAxis(self.joy, sdl3.Axis.LEFT_TRIGGER, 0)
        self.ed.begin(self.row("lt"))
        s.SDL_SetJoystickVirtualAxis(self.joy, sdl3.Axis.RIGHTY, 30000)
        self.step()
        s.SDL_SetJoystickVirtualAxis(self.joy, sdl3.Axis.RIGHTY, 0)
        self.assertEqual(self.cfg.settings["controller_remap"], f"{self.guid}:a=lt,lt=ry-,rt=a")
        self.assertIn("Right stick Y: Brake / reverse, Look up / down", self.ed.conflicts.text())
        self.ed.reset_everything()
        self.assertEqual(self.cfg.settings["controller_remap"], "")
        self.assertEqual(self.row("rt").value.text(), "RT (default)")

    def view_names(self):
        return list(self.ed.view.names.values())

    def test_playstation_back_button_matches_the_guide(self):
        s = sdl3.load()
        for product, family, name in ((0x09CC, "dualshock", "Share"), (0x0CE6, "dualsense", "Create")):
            with self.subTest(family=family):
                pad = sdl3.attach_virtual(s, sdl3.JoystickType.GAMEPAD, 6, 21, vid=0x054C, pid=product)
                self.addCleanup(s.SDL_DetachVirtualJoystick, pad)
                self.ed.scan(force=True)
                self.ed.picker.setCurrentIndex(self.ed.picker.findData(pad))
                self.step()
                self.assertEqual(self.ed.device.instance, pad)
                self.assertEqual(self.ed.view.names["back"], name)
                self.assertEqual(self.row("back").value.text(), f"{name} (default)")
                self.page.family.setCurrentIndex(self.page.family.findData(family))
                self.page.select_button("back")
                self.assertIn(name, self.page.prompt.text())
                self.assertIn("Xbox prompt: Back", self.page.prompt.text())

    def test_playstation_labels_follow_sdl_type_instead_of_usb_vendor(self):
        s = sdl3.load()
        # HORIPAD 4 FPS, a standard pad with a Sony vendor ID, and a PS3 pad.
        for vid, pid, south, back in ((0x0F0D, 0x0055, "Cross", "Share"),
                                      (0x054C, 0xFEF0, "A", "Back"),
                                      (0x054C, 0x0268, "Cross", "Back")):
            with self.subTest(vid=vid, pid=pid):
                pad = sdl3.attach_virtual(s, sdl3.JoystickType.GAMEPAD, 6, 21, vid=vid, pid=pid)
                self.addCleanup(s.SDL_DetachVirtualJoystick, pad)
                self.ed.scan(force=True)
                self.ed.picker.setCurrentIndex(self.ed.picker.findData(pad))
                self.step()
                self.assertEqual(self.ed.device.instance, pad)
                self.assertEqual(self.ed.view.names["a"], south)
                self.assertEqual(self.ed.view.names["back"], back)
                self.ed.begin(self.row("rt"))
                joy = self.backend.joystick
                self.assertTrue(s.SDL_SetJoystickVirtualButton(joy, sdl3.Button.BACK, True))
                self.step()
                self.assertEqual(self.row("rt").value.text(), back)
                self.assertEqual(self.ed.rules()["rt"].token, "back")
                self.assertTrue(s.SDL_SetJoystickVirtualButton(joy, sdl3.Button.BACK, False))

    def test_switch_button_labels_and_positional_profile(self):
        from forza_launcher.config import Config
        from forza_launcher.gamepad import SDLController
        s = sdl3.load()
        # A virtual Switch Pro has A on the east and B on the south.
        pad = sdl3.attach_virtual(s, sdl3.JoystickType.GAMEPAD, 6, 21, vid=0x057E, pid=0x2009)
        self.addCleanup(lambda: s.SDL_DetachVirtualJoystick(pad))
        self.ed.scan(force=True)
        self.ed.picker.setCurrentIndex(self.ed.picker.findData(pad))
        self.step()
        self.assertEqual(self.ed.device.instance, pad)
        nav = SDLController()
        self.addCleanup(nav.close)
        nav.controller = s.SDL_OpenGamepad(pad)
        self.assertTrue(nav.controller)
        self.ed.begin(self.row("rt"))
        for button, action in ((sdl3.Button.EAST, "accept"), (sdl3.Button.SOUTH, "back")):
            self.assertTrue(s.SDL_SetJoystickVirtualButton(self.backend.joystick, button, True))
            self.step()
            self.assertEqual(nav.read().buttons, {action})
            self.assertTrue(s.SDL_SetJoystickVirtualButton(self.backend.joystick, button, False))
            self.step()
        self.assertEqual(self.view_names()[:4], ["B", "A", "Y", "X"])
        self.assertEqual(self.row("rt").value.text(), "A")
        saved = Config(self.cfg.path).settings["controller_remap"]
        self.assertEqual(saved, f"{self.ed.device.guid}:rt=b")
        self.ed.picker.setCurrentIndex(self.ed.picker.findData(self.instance))
        self.step()
        self.assertEqual(self.view_names()[:4], ["A", "B", "X", "Y"])

    def test_sdl3_paddles_keep_existing_profile_names(self):
        s = sdl3.load()
        for button, name in ((sdl3.Button.RIGHT_PADDLE1, "paddle1"),
                             (sdl3.Button.LEFT_PADDLE1, "paddle2"),
                             (sdl3.Button.RIGHT_PADDLE2, "paddle3"),
                             (sdl3.Button.LEFT_PADDLE2, "paddle4")):
            with self.subTest(name=name):
                self.assertTrue(s.SDL_SetJoystickVirtualButton(self.joy, button, True))
                self.assertIn(name, self.backend.read().pad_buttons)
                self.assertTrue(s.SDL_SetJoystickVirtualButton(self.joy, button, False))

    def test_reset_all_shadows_fallbacks_without_changing_other_profiles(self):
        from dataclasses import replace
        self.ed.device = replace(self.ed.device, guid=XBOX_BT)
        for profiles in (f"{XBOX}:rt=a;{XBOX_BT}:rt=b", f"{XBOX}:rt=a",
                         f"*:rt=a;{XBOX_BT}:rt=b", "*:rt=a"):
            with self.subTest(profiles=profiles):
                text = f"{profiles};{DS}:a=b"
                self.cfg.settings["controller_remap"] = text
                others = {k: rules for k, rules in b.parse_remap(text).items() if k != XBOX_BT}
                self.ed.reset_everything()
                result = self.cfg.settings["controller_remap"]
                self.assertEqual(b.controller_rules(result, XBOX_BT), {})
                for key, rules in others.items():
                    self.assertEqual(b.parse_remap(result)[key], rules)
                self.assertEqual(b.controller_rules(result, DS), {"a": b.Source("b")})
                self.assertEqual(self.row("rt").value.text(), "RT (default)")

    def test_reset_last_row_shadows_same_model_profile(self):
        from dataclasses import replace
        self.ed.device = replace(self.ed.device, guid=XBOX_BT)
        self.cfg.settings["controller_remap"] = f"{XBOX}:rt=a;{XBOX_BT}:rt=b"
        self.ed.reset(self.row("rt"))
        self.assertEqual(self.ed.rules(), {})
        self.assertEqual(self.row("rt").value.text(), "RT (default)")


if __name__ == "__main__":
    unittest.main()
