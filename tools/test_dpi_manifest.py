"""forza.exe's application manifest: per-monitor-v2 DPI aware (#418) and the UTF-8 active code page
(#1040); the manifest is well-formed, asks for both, and the resource script embeds it. The built
exe is checked on Windows by tools/tests/utf8-paths/run_windows.py. Run: python tools/test_dpi_manifest.py"""
import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

RES = pathlib.Path(__file__).resolve().parent.parent / "forza-recomp" / "resources"
ASM_V3 = "{urn:schemas-microsoft-com:asm.v3}"
WS_2019 = "{http://schemas.microsoft.com/SMI/2019/WindowsSettings}"


class DpiManifest(unittest.TestCase):
    def test_manifest_asks_for_per_monitor_v2(self):
        root = ET.parse(RES / "forza.manifest").getroot()
        text = {el.tag.split("}")[1]: (el.text or "") for el in root.iter()
                if el.tag.endswith("}dpiAware") or el.tag.endswith("}dpiAwareness")}
        self.assertEqual(text["dpiAware"].strip(), "true/pm")
        self.assertTrue(text["dpiAwareness"].strip().startswith("PerMonitorV2"))

    def test_manifest_asks_for_the_utf8_code_page(self):
        # Only inside <application><windowsSettings>, in the 2019 namespace, does Windows read it.
        root = ET.parse(RES / "forza.manifest").getroot()
        pages = root.findall(f"./{ASM_V3}application/{ASM_V3}windowsSettings/{WS_2019}activeCodePage")
        self.assertEqual([(p.text or "").strip() for p in pages], ["UTF-8"])

    def test_resource_script_embeds_it(self):
        rc = (RES / "app.rc.in").read_text()
        self.assertIn('1 24 "@CMAKE_CURRENT_SOURCE_DIR@/resources/forza.manifest"', rc)

    def test_linker_manifest_is_off_with_the_resource_script(self):
        # With the resource script the manifest is the exe's RT_MANIFEST 1; the linker's own
        # default manifest would be a second one (lld-link stops on the duplicate).
        text = (RES.parent / "CMakeLists.txt").read_text()
        block = re.search(r"^    if\(FORZA_ICON_RC\)\n(.*?)^    else\(\)", text, re.M | re.S)
        self.assertIsNotNone(block, "no if(FORZA_ICON_RC) block in forza-recomp/CMakeLists.txt")
        # Anchored at the line's start: a commented-out line does not count.
        self.assertRegex(block.group(1), r'(?m)^\s*target_link_options\(forza PRIVATE "/MANIFEST:NO"\)')

    def test_llvm_rc_skips_its_own_preprocessing(self):
        # A build folder with letters outside ASCII stalled at the resource step without it (#1040).
        text = (RES.parent / "CMakeLists.txt").read_text()
        rc_branch = text[text.index("    if(CMAKE_RC_COMPILER)"):text.index("    add_executable(forza WIN32")]
        # Anchored at the line's start: a commented-out line does not count.
        self.assertRegex(rc_branch, r"(?m)^\s*include\(cmake/LlvmRc\.cmake\)")
        fix = (RES.parent / "cmake" / "LlvmRc.cmake").read_text()
        self.assertRegex(fix, r'(?m)^\s*string\(APPEND CMAKE_RC_FLAGS " -NO-PREPROCESS"\)')


if __name__ == "__main__":
    unittest.main()
