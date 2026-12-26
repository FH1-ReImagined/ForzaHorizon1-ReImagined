"""The Microsoft Visual C++ redistributable the Windows installer bundles (#497): a versioned
Microsoft download pinned by SHA-256, fetched by ci_fetch.py and signature-checked in release.yml."""
import re
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from forza_launcher import fetch, pins

HERE = Path(__file__).resolve().parent
WORKFLOW = HERE.parent / ".github" / "workflows" / "release.yml"
ISS = HERE / "packaging" / "installer.iss"
BUILD = HERE / "packaging" / "build_installer.ps1"


def iss_function(name, kind="function"):
    text = ISS.read_text(encoding="utf-8")
    start = text.index(f"\n{kind} {name}") + 1
    return text[start:text.index("\nend;", start)]


def iss_section(name):
    """The lines of one [Section] of installer.iss."""
    text = ISS.read_text(encoding="utf-8")
    start = text.index(f"\n[{name}]\n") + len(name) + 3
    end = text.find("\n[", start)
    return text[start:end if end >= 0 else len(text)]


RUNTIME_KEY = r"'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64'"


def needs_vcredist(values, floor):
    """installer.iss NeedsVCRedist run in Python, translated statement by statement from the .iss text itself, so
    an edit to any of its lines changes what these tests see. `values` are the registry values that exist (a missing
    one makes RegQueryDWordValue return False), `floor` what build_installer.ps1 passes (0.0 without a bundled file).
    Inno Setup's Pascal Script evaluates `and`/`or` with short circuits, as Python does."""
    body = iss_function("NeedsVCRedist")
    code = body[body.index("\nbegin") + len("\nbegin"):]
    for name, value in zip(("RuntimeFloorMajor", "RuntimeFloorMinor"), floor):
        code = code.replace("{#%s}" % name, str(value))
    code = re.sub(r"RegQueryDWordValue\(HKLM64, " + re.escape(RUNTIME_KEY) + r", '(\w+)', \1\)", r"reg('\1')", code)

    def py(expr):
        expr = expr.replace("<>", "!=").replace(" = ", " == ")
        names = set(re.findall(r"[A-Za-z_]\w*", re.sub(r"'\w+'", "", expr)))
        assert names <= {"and", "or", "not", "reg", "Installed", "Major", "Minor", "Result", "True", "False"}, names
        return expr
    lines = []
    for statement in (" ".join(st.split()) for st in code.split(";") if st.strip()):
        m = re.fullmatch(r"(?:if (.+) then )?Result := (.+)", statement)
        assert m, f"NeedsVCRedist has a statement this model does not know: {statement}"
        cond, expr = m.groups()
        lines += [f"if {py(cond)}:", f"    Result = {py(expr)}"] if cond else [f"Result = {py(expr)}"]
    scope = {}

    def reg(name):
        if name not in values:
            return False
        scope[name] = values[name]
        return True
    scope["reg"] = reg
    exec("\n".join(lines), {"__builtins__": {}}, scope)
    return scope["Result"]


class VcRedistPinTests(unittest.TestCase):
    def test_the_pin_is_a_versioned_microsoft_download_whose_path_names_its_hash(self):
        url, digest, kind = pins.DOWNLOADS["vc-redist-x64"]
        parts = urlsplit(url)
        self.assertEqual((parts.scheme, parts.hostname), ("https", "download.visualstudio.microsoft.com"))
        self.assertTrue(parts.path.endswith("/VC_redist.x64.exe"))
        self.assertEqual(kind, "file")
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertIn("/" + digest.upper() + "/", parts.path)

    def test_the_release_uses_the_pin_and_checks_microsofts_signature(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("aka.ms/vs/17/release/vc_redist", text)
        self.assertIn("ci_fetch.py vc-redist-x64 vc_redist.x64.exe", text)
        self.assertIn("Get-AuthenticodeSignature -LiteralPath vc_redist.x64.exe", text)
        self.assertIn("O=Microsoft Corporation", text)

    def test_the_pinned_version_is_the_one_the_comment_names(self):
        self.assertRegex(pins.VC_REDIST_VERSION, r"^\d+\.\d+\.\d+\.\d+$")
        source = (HERE / "forza_launcher" / "pins.py").read_text(encoding="utf-8")
        self.assertIn(f"x64 redistributable {pins.VC_REDIST_VERSION} that the Windows installer", source)

    def test_the_pinned_version_is_not_below_the_floor(self):
        self.assertEqual(pins.VC_RUNTIME_FLOOR, (14, 40))
        bundled = tuple(int(x) for x in pins.VC_REDIST_VERSION.split("."))
        self.assertGreaterEqual(bundled[:2], pins.VC_RUNTIME_FLOOR)

    def test_setup_updates_only_a_runtime_below_the_floor(self):
        """#1028: the game needs 14.40 or newer. Setup used to keep any installed runtime; it must not ask a PC that
        already has 14.40 or newer either (an administrator prompt at every launcher update)."""
        floor = pins.VC_RUNTIME_FLOOR
        key = {"Installed": 1}
        cases = [
            ({}, True),                                                     # no key: install, as before
            ({"Installed": 0}, True),
            (key, False),                                                   # no version recorded: as before
            ({**key, "Major": 14}, False),                                  # no Minor: as before
            ({**key, "Major": 14, "Minor": 38, "Bld": 33135}, True),        # older: update it
            ({**key, "Major": 14, "Minor": 39, "Bld": 33523}, True),
            ({**key, "Major": 14, "Minor": 40, "Bld": 33810}, False),       # the floor: nothing
            ({**key, "Major": 14, "Minor": 42, "Bld": 34433}, False),
            ({**key, "Major": 14, "Minor": 44, "Bld": 1}, False),           # older than the bundled build: nothing
            ({**key, "Major": 14, "Minor": 50, "Bld": 35719}, False),
            ({**key, "Major": 14, "Minor": 52, "Bld": 37029}, False),
            ({**key, "Major": 13, "Minor": 99, "Bld": 0}, True),
        ]
        for values, expected in cases:
            self.assertEqual(needs_vcredist(values, floor), expected, values)
        # Built without a bundled redistributable the defines stay 0: only Installed = 1 counts.
        self.assertFalse(needs_vcredist({**key, "Major": 14, "Minor": 0}, (0, 0)))

    def test_the_iss_reads_the_same_key_and_defaults_its_defines(self):
        text = ISS.read_text(encoding="utf-8")
        body = iss_function("NeedsVCRedist")
        self.assertNotIn("'Bld'", body)
        for value in ("Installed", "Major", "Minor"):
            self.assertIn(f"RegQueryDWordValue(HKLM64, 'SOFTWARE\\Microsoft\\VisualStudio\\14.0\\VC\\Runtimes\\x64', "
                          f"'{value}', {value})", body)
        for name in ("RuntimeFloorMajor", "RuntimeFloorMinor"):
            self.assertIn(f'#ifndef {name}\n  #define {name} "0"\n#endif', text)
        # The warning after vc_redist ran, the page and the summary use the same test.
        warn = text[text.index("procedure WarnIfVCRedistMissing"):]
        self.assertIn("if NeedsVCRedist then", warn[:warn.index("\nend;")])
        self.assertIn("Result := not NeedsVCRedist;", text)
        self.assertIn("Check: NeedsVCRedist", text)
        self.assertIn("was not installed or updated", warn)
        self.assertIn("'Install or update the Microsoft Visual C++ 2015-2022 x64 runtime'", text)    # the summary

    def test_the_build_passes_the_pin_and_checks_the_file(self):
        text = BUILD.read_text(encoding="utf-8")
        self.assertIn("pins.VC_REDIST_VERSION", text)
        self.assertIn("pins.VC_RUNTIME_FLOOR", text)
        self.assertIn("VersionInfo.FileVersion", text)
        self.assertIn("[version]$fileVersion -ne [version]$pinned", text)        # the pin is the file
        self.assertIn("[version]$fileVersion -lt [version]$floor", text)         # and not below the floor
        self.assertIn('"/DRuntimeFloorMajor=$($floorParts[0])", "/DRuntimeFloorMinor=$($floorParts[1])"', text)
        self.assertNotIn("/DRedistMajor", text)

    def test_the_runtime_installer_runs_from_code_and_restart_follows_its_exit_code(self):
        """#1028, found on a Windows 11 PC: as a [Run] entry, every runtime update ended with a restart offer
        (RestartIfNeededByRun saw the old runtime's installer queue its cached copy for deletion), and the
        administrator prompt stayed behind as a flashing taskbar button (the redistributable elevated itself from a
        windowless process)."""
        self.assertIn("\nRestartIfNeededByRun=no\n", iss_section("Setup"))
        self.assertNotIn("vc_redist", iss_section("Run"))
        self.assertIn('Source: "{#Redist}"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsVCRedist; '
                      'AfterInstall: InstallVCRedist', iss_section("Files"))
        body = iss_function("InstallVCRedist", "procedure")
        # Setup asks for the elevation itself, waits for the exit code, then warns when it is still missing.
        self.assertIn("ShellExec('runas', ExpandConstant('{tmp}\\vc_redist.x64.exe'), '/install /quiet /norestart', '',", body)
        self.assertIn("ewWaitUntilTerminated, ResultCode)", body)
        self.assertTrue(body.rstrip().endswith("WarnIfVCRedistMissing;"), body)
        # The player is told where the prompt may be waiting.
        self.assertIn("'Windows asks for permission. If no prompt appears, click the flashing shield on the taskbar.'",
                      body)
        # A restart only when the redistributable says so: its exit code, translated from the .iss itself.
        rule = re.search(r"VCRedistNeedsRestart := (.+?);", body).group(1)
        self.assertEqual(set(re.findall(r"[A-Za-z_]\w*", rule)) - {"or", "and", "not"}, {"ResultCode"})
        rule = rule.replace(" = ", " == ").replace("<>", "!=")
        for code, restart in ((0, False), (3010, True), (1641, True), (1638, False), (1602, False), (1, False)):
            self.assertEqual(eval(rule, {"__builtins__": {}}, {"ResultCode": code}), restart, code)
        self.assertEqual(ISS.read_text(encoding="utf-8").count("VCRedistNeedsRestart :="), 1)
        self.assertIn("Result := VCRedistNeedsRestart;", iss_function("NeedRestart"))
        # The file name the code runs is the one the release bundles.
        self.assertIn("-Redist vc_redist.x64.exe", WORKFLOW.read_text(encoding="utf-8"))

    def test_no_code_line_starts_a_section(self):
        """Inno Setup reads any line that starts with "[" as a section tag, also inside [Code] ("Invalid section
        tag" when compiling)."""
        text = ISS.read_text(encoding="utf-8")
        sections = {"Setup", "Messages", "Tasks", "InstallDelete", "Files", "Icons", "Run", "UninstallDelete", "Code"}
        for n, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("["):
                self.assertIn(line.strip().strip("[]"), sections, f"installer.iss:{n}: {line}")

    def run_ci_fetch(self, argv, download):
        with patch.object(sys, "argv", ["ci_fetch.py"] + argv), patch.object(fetch, "download", download):
            runpy.run_path(str(HERE / "packaging" / "ci_fetch.py"), run_name="__main__")

    def test_ci_fetch_copies_a_pinned_file(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "VC_redist.x64.exe"
            source.write_bytes(b"MZ")
            dest = Path(directory) / "out" / "vc_redist.x64.exe"
            self.run_ci_fetch(["vc-redist-x64", str(dest)], lambda name, cache, progress: source)
            self.assertEqual(dest.read_bytes(), b"MZ")

    def test_ci_fetch_says_how_to_update_a_pin_that_no_longer_matches(self):
        def mismatch(name, cache, progress):
            raise RuntimeError("VC_redist.x64.exe: the download does not match its pinned checksum.")
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(SystemExit) as stop:
            self.run_ci_fetch(["vc-redist-x64", str(Path(directory) / "x.exe")], mismatch)
        self.assertIn("pins.py", str(stop.exception.code))
        self.assertIn("download.visualstudio.microsoft.com", str(stop.exception.code))


if __name__ == "__main__":
    unittest.main()
