"""#1040: whether an exe asks for the UTF-8 code page in its manifest (forza_launcher/pe_manifest.py), read from
small PE files made here and checked against tools/pe_resources.py: python3 -m unittest launcher/test_pe_manifest.py"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools"))
from forza_launcher import pe_manifest  # noqa: E402
import pe_resources  # noqa: E402

GAME_MANIFEST = (HERE.parent / "forza-recomp" / "resources" / "forza.manifest").read_bytes()
NO_CODE_PAGE = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
  </windowsSettings></application>
</assembly>"""


def _directory(entries):
    return struct.pack("<IIHHHH", 0, 0, 0, 0, 0, len(entries)) + b"".join(struct.pack("<II", *e) for e in entries)


def resource_section(resources, rva):
    """A resource directory with `resources` {(type, name): data}, each in language 0x409, at `rva`."""
    types = sorted({t for t, _n in resources})
    names = {t: sorted(n for tt, n in resources if tt == t) for t in types}
    count = len(resources)
    root = 16 + 8 * len(types)
    name_dirs, at = {}, root
    for t in types:
        name_dirs[t] = at
        at += 16 + 8 * len(names[t])
    lang_dirs = {}
    for key in sorted(resources):
        lang_dirs[key] = at
        at += 16 + 8
    leaves = {key: at + 16 * i for i, key in enumerate(sorted(resources))}
    at += 16 * count
    blobs, data_at = {}, at
    for key in sorted(resources):
        blobs[key] = data_at
        data_at += (len(resources[key]) + 3) & ~3
    out = _directory([(t, 0x80000000 | name_dirs[t]) for t in types])
    for t in types:
        out += _directory([(n, 0x80000000 | lang_dirs[(t, n)]) for n in names[t]])
    for key in sorted(resources):
        out += _directory([(0x409, leaves[key])])
    for key in sorted(resources):
        out += struct.pack("<IIII", rva + blobs[key], len(resources[key]), 0, 0)
    for key in sorted(resources):
        out += resources[key].ljust((len(resources[key]) + 3) & ~3, b"\0")
    return out


def make_pe(resources=None, plus=True, tail=0):
    """A PE file whose only section is .rsrc (no resource directory at all when `resources` is None), `tail` bytes
    of padding after it (an exe of hundreds of megabytes is not read whole)."""
    rva, raw = 0x2000, 0x400
    rsrc = resource_section(resources, rva) if resources is not None else b"\0" * 16
    optional_size = (112 if plus else 96) + 16 * 8
    dos = bytearray(0x40)
    dos[:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)
    coff = b"PE\0\0" + struct.pack("<HHIIIHH", 0x8664 if plus else 0x14C, 1, 0, 0, 0, optional_size, 0x22)
    optional = bytearray(optional_size)
    struct.pack_into("<H", optional, 0, 0x20B if plus else 0x10B)
    directories = 112 if plus else 96
    struct.pack_into("<I", optional, directories - 4, 16)
    if resources is not None:
        struct.pack_into("<II", optional, directories + 16, rva, len(rsrc))
    section = bytearray(40)
    section[:8] = b".rsrc\0\0\0"
    struct.pack_into("<IIII", section, 8, len(rsrc), rva, len(rsrc), raw)
    head = bytes(dos) + coff + bytes(optional) + bytes(section)
    return head.ljust(raw, b"\0") + rsrc + b"\0" * tail


class Manifest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def exe(self, data):
        self.n += 1
        p = Path(self.tmp.name) / f"forza{self.n}.exe"
        p.write_bytes(data)
        return p

    def test_the_games_manifest_asks_for_utf8(self):
        for plus in (True, False):
            with self.subTest(plus=plus):
                exe = self.exe(make_pe({(24, 1): GAME_MANIFEST, (3, 1): b"icon"}, plus))
                self.assertIs(pe_manifest.utf8_code_page(exe), True)
                self.assertEqual(pe_manifest.process_manifests(exe), [GAME_MANIFEST])
                self.assertEqual([r.data for r in pe_resources.manifests(exe)], [GAME_MANIFEST])   # the build's reader

    def test_an_earlier_game_does_not(self):
        """The forza.exe of an earlier launcher: a manifest without the code page, or none at all."""
        self.assertIs(pe_manifest.utf8_code_page(self.exe(make_pe({(24, 1): NO_CODE_PAGE}))), False)
        self.assertIs(pe_manifest.utf8_code_page(self.exe(make_pe({(3, 1): b"icon only"}))), False)
        self.assertIs(pe_manifest.utf8_code_page(self.exe(make_pe(None))), False)

    def test_only_the_process_manifest_counts(self):
        """Resource 2 (a DLL's isolation manifest) is not what Windows reads for an exe."""
        exe = self.exe(make_pe({(24, 2): GAME_MANIFEST, (24, 1): NO_CODE_PAGE}))
        self.assertIs(pe_manifest.utf8_code_page(exe), False)

    def test_a_commented_out_setting_does_not_count(self):
        text = NO_CODE_PAGE.replace(b"</windowsSettings>",
                                    b"<!-- <activeCodePage>UTF-8</activeCodePage> --></windowsSettings>")
        self.assertIs(pe_manifest.utf8_code_page(self.exe(make_pe({(24, 1): text}))), False)

    def test_other_spellings_windows_reads(self):
        for text in (GAME_MANIFEST.replace(b">UTF-8<", b">utf-8<"),
                     GAME_MANIFEST.replace(b"<activeCodePage xmlns", b"<ws:activeCodePage xmlns:ws").replace(
                         b"</activeCodePage>", b"</ws:activeCodePage>"),
                     b"\xef\xbb\xbf" + GAME_MANIFEST,
                     b"\xff\xfe" + GAME_MANIFEST.decode("utf-8").encode("utf-16-le")):
            with self.subTest(text=text[:12]):
                self.assertIs(pe_manifest.utf8_code_page(self.exe(make_pe({(24, 1): text}))), True)
        legacy = GAME_MANIFEST.replace(b">UTF-8<", b">Legacy<")
        self.assertIs(pe_manifest.utf8_code_page(self.exe(make_pe({(24, 1): legacy}))), False)
        inherited = NO_CODE_PAGE.replace(b"<windowsSettings>", b'<windowsSettings xmlns:ws="http://schemas.microsoft'
                                         b'.com/SMI/2019/WindowsSettings"><ws:activeCodePage>UTF-8</ws:activeCodePage>')
        self.assertIs(pe_manifest.utf8_code_page(self.exe(make_pe({(24, 1): inherited}))), True)

    def test_only_the_2019_windows_settings_namespace_counts(self):
        """Windows honours activeCodePage only in http://schemas.microsoft.com/SMI/2019/WindowsSettings: one without
        it (or in another namespace) is ignored, so such an exe keeps the PC's code page."""
        ns = b' xmlns="http://schemas.microsoft.com/SMI/2019/WindowsSettings"'
        self.assertIn(ns, GAME_MANIFEST)
        for text in (GAME_MANIFEST.replace(ns, b""),                                   # the asm.v3 namespace
                     GAME_MANIFEST.replace(ns, ns.replace(b"2019", b"2016")),
                     GAME_MANIFEST.replace(ns, b' xmlns="urn:example"'),
                     GAME_MANIFEST.replace(b"</assembly>", b"")):                     # no XML: Windows refuses it
            with self.subTest(text=text[-120:]):
                self.assertIs(pe_manifest.utf8_code_page(self.exe(make_pe({(24, 1): text}))), False)

    def test_what_is_not_an_exe_is_unknown(self):
        for data in (b"", b"MZ", b"\x7fELF" + b"\0" * 200, make_pe({(24, 1): GAME_MANIFEST})[:0x300]):
            with self.subTest(data=data[:4]):
                self.assertIsNone(pe_manifest.utf8_code_page(self.exe(data)))
        self.assertIsNone(pe_manifest.utf8_code_page(Path(self.tmp.name) / "missing.exe"))

    def test_only_the_resources_are_read(self):
        exe = self.exe(make_pe({(24, 1): GAME_MANIFEST}, tail=8 << 20))
        sizes = []
        real_open = open

        def counting_open(*a, **k):
            f = real_open(*a, **k)
            read = f.read
            f.read = lambda n=-1: sizes.append(n) or read(n)
            return f
        with mock.patch("builtins.open", counting_open):
            self.assertIs(pe_manifest.utf8_code_page(exe), True)
        self.assertNotIn(-1, sizes)
        self.assertLess(sum(sizes), 16 << 10)

    def test_a_changed_exe_is_read_again(self):
        exe = self.exe(make_pe({(24, 1): NO_CODE_PAGE}))
        self.assertIs(pe_manifest.utf8_code_page(exe), False)
        exe.write_bytes(make_pe({(24, 1): GAME_MANIFEST}) + b"\0")     # rebuilt: another size
        self.assertIs(pe_manifest.utf8_code_page(exe), True)


if __name__ == "__main__":
    unittest.main()
