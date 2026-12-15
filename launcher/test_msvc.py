"""Visual Studio selection (issue #37): python3 -m unittest launcher/test_msvc.py"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import build_env as be   # noqa: E402

VSWHERE = json.dumps([
    {"installationPath": r"C:\VS\2017\Professional", "installationVersion": "15.9.28307.1000",
     "displayName": "Visual Studio Professional 2017", "catalog": {"productDisplayVersion": "15.9.36"}},
    {"installationPath": r"C:\VS\2022\BuildTools", "installationVersion": "17.14.36811.4",
     "displayName": "Visual Studio Build Tools 2022", "catalog": {"productDisplayVersion": "17.14.5"}},
    {"installationPath": r"C:\VS\2019\Community", "installationVersion": "16.11.40",
     "displayName": "Visual Studio Community 2019"},
    {"installationPath": r"C:\VS\2022\Old", "installationVersion": "17.2.5",
     "displayName": "Visual Studio Community 2022", "catalog": {"productDisplayVersion": "17.2.5"}},
])


class Fake:
    """A toolset on disk: include dirs holding the named headers."""

    def __init__(self, tmp, headers, tools_version, windows_h=True):
        self.inc = Path(tmp) / f"inc{tools_version}"
        self.inc.mkdir(parents=True)
        for h in headers + (["windows.h"] if windows_h else []):
            (self.inc / h).write_text("")
        self.env = {"INCLUDE": str(self.inc), "LIB": "x", "VCToolsVersion": tools_version}


class MsvcSelection(unittest.TestCase):
    def test_parse_sorted_newest_first(self):
        v = be.parse_vswhere(VSWHERE)
        self.assertEqual([x.version[:2] for x in v], [(17, 14), (17, 2), (16, 11), (15, 9)])
        self.assertIn("2022", v[0].name)

    def test_garbage_vswhere(self):
        self.assertEqual(be.parse_vswhere(""), [])
        self.assertEqual(be.parse_vswhere("not json"), [])

    def test_2017_only_falls_back(self):
        inst = be.parse_vswhere(json.dumps([json.loads(VSWHERE)[0]]))
        logs = []
        env, path = be.find_msvc(logs.append, inst, load=lambda p: self.fail("vcvars must not run for VS 2017"))
        self.assertIsNone(env)
        self.assertTrue(any("skipping" in l and "2017" in l and "<expected>" in l for l in logs), logs)
        self.assertIn("downloaded instead", logs[-1])

    def test_picks_newest_compatible(self):
        with tempfile.TemporaryDirectory() as tmp:
            new = Fake(tmp, ["expected", "span", "bit"], "14.44.35207")
            logs = []
            env, path = be.find_msvc(logs.append, be.parse_vswhere(VSWHERE), load=lambda p: new.env)
            self.assertEqual(path, r"C:\VS\2022\BuildTools")
            self.assertIn("2017", logs[0])        # the list of what was found
            self.assertEqual(len(logs), 2)        # newest first: the older ones are never tried
            self.assertIn("using Visual Studio Build Tools 2022 17.14.5", logs[-1])

    def test_newest_unusable_goes_on_to_older(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Fake(tmp, ["expected", "span", "bit"], "14.38.1")
            envs = {r"C:\VS\2022\BuildTools": {}, r"C:\VS\2022\Old": good.env}
            inst = be.parse_vswhere(VSWHERE)
            inst[1].version = (17, 8)                    # an older but compatible 2022
            logs = []
            env, path = be.find_msvc(logs.append, inst, load=lambda p: envs.get(p, {}))
            self.assertEqual(path, r"C:\VS\2022\Old")
            self.assertTrue(any("skipping" in l and "BuildTools" in l and "INCLUDE" in l for l in logs), logs)

    def test_old_toolset_inside_2022(self):
        # a 2022 install that only holds the 2019 toolset (14.29): version says yes, the toolset says no
        with tempfile.TemporaryDirectory() as tmp:
            old = Fake(tmp, ["span", "bit"], "14.29.30133")
            logs = []
            env, _ = be.find_msvc(logs.append, be.parse_vswhere(VSWHERE)[:1], load=lambda p: old.env)
            self.assertIsNone(env)
            self.assertTrue(any("14.29" in l for l in logs), logs)

    def test_missing_header_and_sdk(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("<expected>", be.msvc_env_problem(Fake(tmp, ["span", "bit"], "14.40.1").env))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("Windows SDK", be.msvc_env_problem(Fake(tmp, ["expected", "span", "bit"], "14.40.1", False).env))
        self.assertIn("no INCLUDE", be.msvc_env_problem({}))

    def test_no_vs_at_all(self):
        logs = []
        self.assertEqual(be.find_msvc(logs.append, []), (None, ""))
        self.assertIn("no Visual Studio", logs[0])


class VcvarsOutput(unittest.TestCase):
    """#1040: RECOMPLAUNCHER_DATA (the data folder) is in the output of `set`; a folder with letters outside ASCII
    must neither stop the build (cmd's OEM byte 0x81 for ü is no character of code page 1252) nor reach it garbled
    (the vcvars environment becomes the build's whole environment). Checked on Windows 11 with ACP 1252 / OEM 437:
    without /u `set` wrote C:\\Spiele\\Gr\\x81\\xe1e and Python stopped with UnicodeDecodeError."""
    DATA = "C:\\Spiele\\Grüße É Å ì Ø Россия"

    def vs(self, tmp):
        bat = Path(tmp) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
        bat.parent.mkdir(parents=True)
        bat.write_text("")
        return tmp

    def lines(self):
        return f"INCLUDE=C:\\inc\r\nLIB=C:\\lib\r\nVCToolsVersion=14.44.35207\r\nRECOMPLAUNCHER_DATA={self.DATA}\r\n"

    def test_cmd_writes_utf16_and_every_value_comes_back_exactly(self):
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw))
            return be.subprocess.CompletedProcess(cmd, 0, self.lines().encode("utf-16-le"), b"")
        with tempfile.TemporaryDirectory() as tmp:
            env = be.load_vcvars(self.vs(tmp), run=run)
        self.assertEqual(env["RECOMPLAUNCHER_DATA"], self.DATA)
        self.assertEqual((env["INCLUDE"], env["LIB"], env["VCToolsVersion"]), ("C:\\inc", "C:\\lib", "14.44.35207"))
        cmd, kw = calls[0]
        self.assertTrue(cmd.startswith("cmd /u /c "), cmd)          # UTF-16 output of the built-in set
        self.assertNotIn("text", kw)                                 # bytes: never the ANSI code page's strict decode
        self.assertNotIn("encoding", kw)

    def test_output_without_utf16_is_read_in_the_oem_code_page_without_stopping(self):
        oem = self.lines().encode("cp437", "replace")                # what cmd without /u writes (OEM 437)
        self.assertIn(b"\x81", oem)                                  # the byte code page 1252 has no character for
        text = be.set_output_text(oem)
        self.assertIn("INCLUDE=C:\\inc", text)
        self.assertIn("RECOMPLAUNCHER_DATA=C:\\Spiele\\", text)
        self.assertEqual(be.set_output_text("already text"), "already text")
        self.assertEqual(be.set_output_text(None), "")
        self.assertEqual(be.set_output_text("\ufeffA=1".encode("utf-16-le")), "A=1")

    def test_a_vcvars_that_cannot_run_gives_no_environment(self):
        def run(cmd, **kw):
            raise be.subprocess.TimeoutExpired(cmd, 120)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(be.load_vcvars(self.vs(tmp), run=run), {})
            self.assertEqual(be.load_vcvars(str(Path(tmp) / "none"), run=lambda *a, **k: self.fail("ran")), {})


if __name__ == "__main__":
    unittest.main()
