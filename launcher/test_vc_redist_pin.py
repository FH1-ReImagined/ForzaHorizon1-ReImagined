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


def iss_function(name):
    text = ISS.read_text(encoding="utf-8")
    start = text.index(f"function {name}")
    return text[start:text.index("\nend;", start)]


def needs_vcredist(values, bundled):
    """installer.iss NeedsVCRedist run in Python: its control flow written out here, its version comparison
    taken from the .iss itself (Pascal turned into Python), with the bundled version as build_installer.ps1
    passes it (0.0.0 without a bundled file)."""
    body = iss_function("NeedsVCRedist")
    compare = re.search(r"Result := (\(Major < \{#RedistMajor\}\).*?);", body, re.S).group(1)
    for name, value in zip(("RedistMajor", "RedistMinor", "RedistBld"), bundled):
        compare = compare.replace("{#%s}" % name, str(value))
    compare = " ".join(compare.split()).replace("<>", "!=").replace(" = ", " == ")
    result = True
    if "Installed" in values:
        result = values["Installed"] != 1
    if not result and all(k in values for k in ("Major", "Minor", "Bld")):
        result = eval(compare, {"__builtins__": {}}, {k: values[k] for k in ("Major", "Minor", "Bld")})
    return result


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

    def test_setup_installs_over_an_older_runtime_and_keeps_a_current_one(self):
        """#1028: the game needs 14.40 or newer; Setup used to keep any installed runtime."""
        bundled = tuple(int(x) for x in pins.VC_REDIST_VERSION.split(".")[:3])
        key = {"Installed": 1}
        cases = [
            ({}, True),                                                     # no key: install, as before
            ({"Installed": 0}, True),
            (key, False),                                                   # no version recorded: as before
            ({**key, "Major": 14, "Minor": 38, "Bld": 33135}, True),        # older: install over it
            ({**key, "Major": 14, "Minor": 44, "Bld": bundled[2] - 1}, True),
            ({**key, "Major": 14, "Minor": 44, "Bld": bundled[2]}, False),  # the bundled one: nothing
            ({**key, "Major": 14, "Minor": 50, "Bld": 1}, False),           # newer: nothing (it never downgrades)
            ({**key, "Major": 15, "Minor": 0, "Bld": 0}, False),
            ({**key, "Major": 14, "Minor": 38}, False),                     # no Bld: as before
        ]
        self.assertEqual(bundled[:2], (14, 44))
        for values, expected in cases:
            self.assertEqual(needs_vcredist(values, bundled), expected, values)
        # Built without a bundled redistributable the defines stay 0: only Installed = 1 counts.
        self.assertFalse(needs_vcredist({**key, "Major": 14, "Minor": 0, "Bld": 0}, (0, 0, 0)))

    def test_the_iss_reads_the_same_key_and_defaults_its_defines(self):
        text = ISS.read_text(encoding="utf-8")
        body = iss_function("NeedsVCRedist")
        for value in ("Installed", "Major", "Minor", "Bld"):
            self.assertIn(f"RegQueryDWordValue(HKLM64, 'SOFTWARE\\Microsoft\\VisualStudio\\14.0\\VC\\Runtimes\\x64', "
                          f"'{value}', {value})", body)
        for name in ("RedistMajor", "RedistMinor", "RedistBld"):
            self.assertIn(f'#ifndef {name}\n  #define {name} "0"\n#endif', text)
        # The warning after vc_redist ran, the page and the summary use the same test.
        warn = text[text.index("procedure WarnIfVCRedistMissing"):]
        self.assertIn("if NeedsVCRedist then", warn[:warn.index("\nend;")])
        self.assertIn("Result := not NeedsVCRedist;", text)
        self.assertIn("Check: NeedsVCRedist", text)

    def test_the_build_passes_the_pin_and_checks_the_file(self):
        text = BUILD.read_text(encoding="utf-8")
        self.assertIn("pins.VC_REDIST_VERSION", text)
        self.assertIn("VersionInfo.FileVersion", text)
        self.assertIn('"/DRedistMajor=$($parts[0])", "/DRedistMinor=$($parts[1])", "/DRedistBld=$($parts[2])"', text)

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
