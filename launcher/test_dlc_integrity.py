"""Damaged DLC is named at Install DLC, at Play and in crash reports, also when it came as an extracted
folder (a Xenia content folder) that has no hash table (#86, #327, #422):
python3 -m unittest launcher/test_dlc_integrity.py"""
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import crash_report, dlccheck, fan_dlc, game, installer, paths  # noqa: E402
from forza_launcher.config import Config  # noqa: E402
from forza_launcher.fm4cars import PACKAGE as FM4_CARS  # noqa: E402
from test_xcontent import build as build_stfs  # noqa: E402

RALLY = "6F6992766050D818245ADD408031E280FB5F4E634D"
ZIP = "Media/DLCZips/ColoradoDirt_pri_65.zip"
GOOD = bytes(range(256)) * 64          # 16 KB: four 4 KB blocks
DLC = Path("0000000000000000") / "4D5309C9"
# The two ZIPREAD lines of the #422 log (a player's Windows game on the bad Rally copy).
ZIPREAD = [
    "[2026-10-25 12:43:50.892] [error] [core] [t4044] ZIPREAD: stream 2E97D8A0 (method 21, 32768 of 81792 "
    "bytes out, input 28426 of 28426 read, 0 left, block 2E444A80 state 4/4 at +D728A, pages 00000000) "
    "cannot go on; the read ends short (#86)",
    "[2026-10-25 12:43:50.892] [error] [core] [t4044] ZIPREAD: stream 2E97D8A0 input at BF84D12A, CRC-32 "
    "e4eba1e0, per 2 KB: 3726f23a 7ef3c8b5",
    "[2026-10-25 12:43:51.116] [critical] [core] [t30928] Unhandled read fault at host 0x1000000044 "
    "(pc forza.exe+0x174283A)",
]


def sha1(data):
    return hashlib.sha1(data).hexdigest()


class Fixture(unittest.TestCase):
    """A manifest for one package (the Rally pack's name, a synthetic 16 KB zip and a small file) with
    blocks 1-2 of the zip known to be damaged in a bad copy."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        manifest = self.root / "dlc.json"
        manifest.write_text(json.dumps({
            "known_damage": {RALLY: {ZIP: [{"offset": 4096, "size": 8192, "sha1": sha1(GOOD[4096:12288]),
                                            "effect": "Kettle Hills stage 1 crashes", "zipread_crc": "e4eba1e0"}]}},
            "packages": {RALLY: {ZIP: [len(GOOD), sha1(GOOD)], "Media/1600.puboffer": [3, sha1(b"abc")]}},
        }))
        patcher = mock.patch.object(dlccheck, "MANIFEST", manifest)
        patcher.start()
        self.addCleanup(patcher.stop)

    def folder(self, where: Path, zip_bytes=GOOD, offer=True, name=RALLY):
        """An extracted package as Xenia leaves it: <where>/<name>/Media/..."""
        pkg = where / name
        (pkg / "Media" / "DLCZips").mkdir(parents=True)
        (pkg / ZIP).write_bytes(zip_bytes)
        if offer:
            (pkg / "Media" / "1600.puboffer").write_bytes(b"abc")
        return pkg


def damaged(data=GOOD):
    out = bytearray(data)
    out[5000:5010] = b"\xff" * 10       # inside the known damaged region (blocks 1-2)
    return bytes(out)


class Compare(Fixture):
    def test_intact_copy_passes(self):
        self.assertEqual(dlccheck.compare(RALLY, {ZIP: (len(GOOD), sha1(GOOD)),
                                                  "Media/1600.puboffer": (3, sha1(b"abc"))}), [])

    def test_changed_bytes_and_missing_files_are_named(self):
        bad = dlccheck.compare(RALLY.lower(), {ZIP.lower(): (len(GOOD), sha1(damaged()))})
        self.assertEqual(len(bad), 2)
        self.assertIn(ZIP, bad[0])
        self.assertIn("differs from an intact copy", bad[0])
        self.assertIn("1 file(s) are missing (Media/1600.puboffer)", bad[1])

    def test_unknown_package_is_not_checked(self):
        self.assertEqual(dlccheck.compare("DEADBEEF", {}), [])


class InstallFromFolder(Fixture):
    """Setup > DLC with a Xenia content folder: every copied file is hashed while it is copied."""

    def install(self, source):
        logs, bad = [], []
        n = installer.install_dlc_folder(str(source), self.root / "data", lambda *_: None, log=logs.append,
                                         damaged=bad)
        return n, logs, bad

    def test_damaged_xenia_copy_installs_with_a_named_warning(self):
        source = self.root / "content" / "0000000000000000" / "4D5309C9" / "00000002"
        self.folder(source, damaged())
        n, logs, bad = self.install(self.root / "content")
        self.assertEqual(n, 1)
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0][0], "Rally Expansion Pack")
        self.assertIn(ZIP, bad[0][1])
        self.assertTrue(any(line.startswith("WARNING: " + RALLY) and ZIP in line for line in logs), logs)
        note = installer.damaged_note(bad)
        self.assertIn("Damaged: Rally Expansion Pack", note)
        self.assertIn("intact copy of the package file", note)

    def test_partial_copy_is_reported(self):
        self.folder(self.root / "src", GOOD[:4096], offer=False)
        _n, _logs, bad = self.install(self.root / "src")
        self.assertEqual([p for _, p in bad][0], f"{ZIP} differs from an intact copy")
        self.assertIn("missing (Media/1600.puboffer)", bad[1][1])

    def test_intact_copy_installs_quietly(self):
        self.folder(self.root / "src")
        n, logs, bad = self.install(self.root / "src")
        self.assertEqual((n, bad), (1, []))
        self.assertFalse(any("WARNING" in line for line in logs))
        installed = self.root / "data" / DLC / "00000002" / RALLY / ZIP
        self.assertEqual(installed.read_bytes(), GOOD)
        self.assertEqual(installer.damaged_note([]), "")

    def test_package_file_with_failing_blocks_is_reported_too(self):
        data = bytearray(build_stfs(GOOD, damage_block=1))
        struct.pack_into(">I", data, 0x344, installer.install_dlc.MARKETPLACE)
        struct.pack_into(">I", data, 0x360, installer.install_dlc.TITLE_ID)
        src = self.root / "pkgs"
        src.mkdir()
        (src / RALLY).write_bytes(data)
        _n, logs, bad = self.install(src)
        self.assertEqual(len(bad), 1, logs)
        self.assertIn("damaged 4 KB block", bad[0][1])


class DeepDataFolder(Fixture):
    """#1283: in a deep data folder a pack's files pass Windows' 260-character limit, so Install DLC and the
    check at Play must use the extended form of the path."""

    def setUp(self):
        super().setUp()
        # As in the report: a data folder of 104 characters (longer where the temporary folder is).
        self.data = self.root / ("d" * max(8, 104 - len(str(self.root)) - 1))
        self.data.mkdir()
        # The fixture removes its folder through the plain path, which cannot reach these files on a Windows PC
        # with long paths off (the default).
        for folder in (self.data, self.root / "src"):
            self.addCleanup(shutil.rmtree, paths.long_path(folder), ignore_errors=True)
        self.deep = Path("Media/DLCZips/1600_pri_65/Media/gamemodes/animations") / ("a" * 40) / "cutscenes.xml"
        self.installed = self.data / DLC / "00000002" / RALLY / self.deep
        self.assertGreater(len(str(self.installed)), 260)
        dlccheck.MANIFEST.write_text(json.dumps({"packages": {RALLY: {self.deep.as_posix(): [3, sha1(b"abc")]}}}))
        self.source = self.root / "src" / RALLY
        paths.long_path((self.source / self.deep).parent).mkdir(parents=True)
        paths.long_path(self.source / self.deep).write_bytes(b"abc")

        # GitHub's Windows PCs may have long paths switched on, which hides a plain path, so the calls themselves
        # are checked. Off Windows long_path changes nothing: a link stands in for the prefix there.
        if paths.IS_WINDOWS:
            self.mark = "\\\\?\\"
        else:
            self.mark = str(self.root / "extended")
            Path(self.mark).symlink_to("/", target_is_directory=True)
            patcher = mock.patch.object(paths, "long_path", side_effect=lambda p, windows=None: Path(
                p if str(p).startswith(self.mark) else self.mark + str(p)))
            patcher.start()
            self.addCleanup(patcher.stop)

    def install(self, source, function):
        logs, calls = [], []
        real = getattr(installer.install_dlc, function)

        def spy(*args, **kwargs):
            calls.append(args)
            return real(*args, **kwargs)

        with mock.patch.object(installer.install_dlc, function, spy):
            n = installer.install_dlc_folder(str(source), self.data, lambda *_: None, log=logs.append)
        self.assertEqual((n, len(calls)), (1, 1), logs)
        self.assertFalse([line for line in logs if self.mark in line or "WARNING" in line], logs)
        return calls[0], logs

    def test_an_extracted_folder(self):
        (source, _name, _header, data), _logs = self.install(self.root / "src", "install_folder")
        self.assertTrue(source.startswith(self.mark), source)
        self.assertTrue(data.startswith(self.mark), data)
        self.assertEqual(paths.long_path(self.installed).read_bytes(), b"abc")

    def test_a_package_file(self):
        data = bytearray(build_stfs(GOOD))
        struct.pack_into(">I", data, 0x344, installer.install_dlc.MARKETPLACE)
        struct.pack_into(">I", data, 0x360, installer.install_dlc.TITLE_ID)
        source = self.root / "pkgs"
        source.mkdir()
        (source / RALLY).write_bytes(data)
        written = []
        real = installer.xcontent_extract.extraction_path
        with mock.patch.object(installer.xcontent_extract, "extraction_path",
                               side_effect=lambda *a: written.append(real(*a)) or written[-1]):
            (_package, user_data), logs = self.install(source, "install")
        self.assertTrue(user_data.startswith(self.mark), user_data)
        # Where the files really go: extraction_path works the path out again (off Windows it follows the link).
        prefix = self.mark if paths.IS_WINDOWS else os.path.realpath(self.data)
        self.assertTrue(written and all(str(p).startswith(prefix) for p in written), written)
        self.assertTrue(any(str(self.data) in line for line in logs), logs)
        self.assertEqual((self.data / DLC / "00000002" / RALLY / "b.bin").read_bytes(), GOOD)

    def test_a_failed_copy_is_logged_with_plain_paths(self):
        real, logs = installer.dlccheck.copy_file, []

        def full(src, dst):
            if os.path.basename(src) == "cutscenes.xml":
                raise OSError(28, "No space left on device", dst)
            return real(src, dst)

        with mock.patch.object(installer.dlccheck, "copy_file", full), self.assertRaises(installer.InstallError):
            installer.install_dlc_folder(str(self.root / "src"), self.data, lambda *_: None, log=logs.append)
        failed = [line for line in logs if "No space left" in line]
        self.assertEqual(len(failed), 1, logs)
        part = self.data / DLC / "00000002" / (RALLY + ".part") / self.deep
        self.assertIn(f"{self.source / self.deep} to {part} (", failed[0])
        self.assertNotIn(self.mark, failed[0])

    def test_a_package_file_that_cannot_be_written_names_the_plain_path(self):
        data = bytearray(build_stfs(GOOD))
        struct.pack_into(">I", data, 0x344, installer.install_dlc.MARKETPLACE)
        struct.pack_into(">I", data, 0x360, installer.install_dlc.TITLE_ID)
        source = self.root / "pkgs"
        source.mkdir()
        (source / RALLY).write_bytes(data)
        real = installer.xcontent_extract.extraction_path
        target = self.data / DLC / "00000002" / RALLY / "b.bin"

        def full(pkg, entry, outdir):
            real(outdir, entry.path)
            raise OSError(28, "No space left on device", os.path.join(outdir, entry.path))

        with mock.patch.object(installer.xcontent_extract, "extract", full), \
                self.assertRaises(installer.InstallError) as caught:
            installer.install_dlc_folder(str(source), self.data, lambda *_: None, log=lambda _: None)
        self.assertEqual(str(caught.exception), f"No space left on device: {target}")

    def test_a_single_error_is_shown_with_its_plain_path(self):
        long, plain = "\\\\?\\C:\\deep\\data", "C:\\deep\\data"
        error = OSError(13, "Permission denied", long + "\\pack\\a.xml")
        self.assertEqual(installer._copy_error(error, [(long, plain)]),
                         "Permission denied: C:\\deep\\data\\pack\\a.xml")
        for long, plain in (("\\\\?\\D:\\real\\a.xml", "D:\\real\\a.xml"),
                            ("\\\\?\\UNC\\pc\\share\\a.xml", "\\\\pc\\share\\a.xml")):
            self.assertEqual(installer._copy_error(OSError(13, "Permission denied", long), []),
                             f"Permission denied: {plain}")

    def test_the_check_at_play(self):
        paths.long_path(self.installed.parent).mkdir(parents=True)
        paths.long_path(self.installed).write_bytes(b"abc")
        seen = []
        real = dlccheck._index
        with mock.patch.object(dlccheck, "_index", side_effect=lambda folder: seen.append(str(folder)) or real(folder)):
            self.assertEqual(dlccheck.installed_problems(self.data), [])
        self.assertTrue(seen and seen[0].startswith(self.mark), seen)


class PartOfAPack(Fixture):
    """0.5.0's Install DLC stopped in a deep folder after 8 of the Rally pack's 452 files, with no header, and the
    launcher called the pack installed (#1283)."""

    def setUp(self):
        super().setUp()
        self.data = self.root / "data"
        self.packs = self.data / DLC / "00000002"

    def package(self, name):
        """A package file whose one file is b.bin."""
        data = bytearray(build_stfs(GOOD))
        struct.pack_into(">I", data, 0x344, installer.install_dlc.MARKETPLACE)
        struct.pack_into(">I", data, 0x360, installer.install_dlc.TITLE_ID)
        source = self.root / "pkgs"
        source.mkdir()
        (source / name).write_bytes(data)
        return source

    def test_installing_an_extracted_folder_again_completes_it(self):
        self.folder(self.packs, offer=False)
        self.assertEqual(dlccheck.incomplete(self.data), [(RALLY, "1 of its 2 files is missing or of another size")])
        self.assertEqual(len(dlccheck.installed_problems(self.data)), 1)        # Play warns as well
        self.assertIn("Rally Expansion Pack: 1 of its 2 files", dlccheck.incomplete_text(dlccheck.incomplete(self.data)))
        self.folder(self.root / "src")
        installer.install_dlc_folder(str(self.root / "src"), self.data, lambda *_: None, log=lambda _: None)
        self.assertEqual(dlccheck.incomplete(self.data), [])
        self.assertEqual(dlccheck.installed_problems(self.data), [])
        self.assertEqual(dlccheck.incomplete_text([]), "")

    def test_installing_a_package_file_again_completes_it(self):
        dlccheck.MANIFEST.write_text(json.dumps({"packages": {RALLY: {"b.bin": [len(GOOD), sha1(GOOD)]}}}))
        dlccheck._load.cache_clear()
        self.addCleanup(dlccheck._load.cache_clear)
        source = self.package(RALLY)

        def stopped(pkg, entry, outdir):
            os.makedirs(outdir)
            Path(outdir, "b.bin").write_bytes(GOOD[:100])
            raise OSError(28, "No space left on device", outdir)

        with mock.patch.object(installer.xcontent_extract, "extract", stopped), \
                self.assertRaises(installer.InstallError):
            installer.install_dlc_folder(str(source), self.data, lambda *_: None, log=lambda _: None)
        self.assertEqual(dlccheck.incomplete(self.data), [(RALLY, "1 of its 1 files is missing or of another size")])
        installer.install_dlc_folder(str(source), self.data, lambda *_: None, log=lambda _: None)
        self.assertEqual(dlccheck.incomplete(self.data), [])
        self.assertEqual((self.packs / RALLY / "b.bin").read_bytes(), GOOD)

    def header(self, name):
        path = self.data / DLC / "Headers" / "00000002" / (name + ".header")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return path

    def test_a_larger_file_is_of_another_size(self):
        self.folder(self.packs, GOOD + b"more")
        self.assertEqual(dlccheck.incomplete(self.data), [(RALLY, "1 of its 2 files is missing or of another size")])
        self.assertIn("is missing or of another size", dlccheck.installed_problems(self.data)[0][1])

    def test_a_missing_header_is_all_that_is_said(self):
        """For a pack that is in the list and has all its files, and for one that is not in it."""
        self.folder(self.packs)
        (self.packs / "DEADBEEF" / "Media").mkdir(parents=True)
        (self.packs / FM4_CARS).mkdir()       # the launcher's own: Install DLC does not make it
        partial, bare = dlccheck.installed_state(self.data)
        self.assertEqual((partial, bare), ([], sorted([RALLY, "DEADBEEF"])))
        text = dlccheck.without_header_text(bare)
        self.assertIn("no .header file:\n- Rally Expansion Pack", text)
        self.assertIn("- DEADBEEF", text)
        self.assertNotIn("crash", text)
        self.assertNotIn("not complete", text)
        self.assertEqual(dlccheck.state_summary(partial, bare), "2 without a header")
        self.header(RALLY)
        self.header("DEADBEEF")
        self.assertEqual(dlccheck.installed_state(self.data), ([], []))
        self.assertEqual(dlccheck.without_header_text([]), "")
        self.assertEqual(dlccheck.installed_state(self.root / "nothing-here"), ([], []))

    def test_a_part_of_a_pack_without_its_header_is_named_once(self):
        self.folder(self.packs, offer=False)
        partial, bare = dlccheck.installed_state(self.data)
        self.assertEqual(([name for name, _what in partial], bare), ([RALLY], []))

    def test_nothing_is_said_about_a_header_that_cannot_be_looked_at(self):
        self.folder(self.packs)
        (self.packs / "DEADBEEF").mkdir()
        real = os.stat

        def denied(path, *a, **k):
            if str(path).endswith(RALLY + ".header"):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, *a, **k)

        with mock.patch.object(os, "stat", denied), mock.patch.object(Path, "is_file", lambda p: bool(denied(p))):
            self.assertEqual(dlccheck.installed_state(self.data), ([], ["DEADBEEF"]))
            self.assertIsNone(fan_dlc.header_file(self.data / DLC / "Headers" / "00000002", RALLY))

    def test_nothing_is_said_about_a_pack_that_cannot_be_read(self):
        self.folder(self.packs, offer=False)
        self.header(RALLY)
        real = os.scandir

        def denied(path=".", *a):
            if "DLCZips" in str(path):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, *a)

        with mock.patch.object(os, "scandir", denied):
            self.assertEqual(dlccheck.installed_state(self.data), ([], []))

    def test_a_list_in_another_form_checks_nothing(self):
        self.folder(self.packs, offer=False)
        self.header(RALLY)
        self.addCleanup(dlccheck._load.cache_clear)
        for text in ("[]", '{"packages": {"%s": ["b.bin"]}}' % RALLY, "not JSON"):
            dlccheck.MANIFEST.write_text(text)
            dlccheck._load.cache_clear()
            self.assertEqual(dlccheck.installed_state(self.data), ([], []))

    def test_a_reinstall_that_stops_is_seen(self):
        """The pack was whole, with its header, and is not in the list."""
        name = "DEADBEEF" * 5 + "4D"
        source = self.package(name)
        installer.install_dlc_folder(str(source), self.data, lambda *_: None, log=lambda _: None)
        header = self.data / DLC / "Headers" / "00000002" / (name + ".header")
        self.assertTrue(header.is_file())
        self.assertEqual(dlccheck.installed_state(self.data), ([], []))

        def stopped(pkg, entry, outdir):
            Path(outdir, "b.bin").write_bytes(GOOD[:100])
            raise OSError(28, "No space left on device", outdir)

        with mock.patch.object(installer.xcontent_extract, "extract", stopped), \
                self.assertRaises(installer.InstallError):
            installer.install_dlc_folder(str(source), self.data, lambda *_: None, log=lambda _: None)
        self.assertEqual(dlccheck.installed_state(self.data), ([], [name]))
        installer.install_dlc_folder(str(source), self.data, lambda *_: None, log=lambda _: None)
        self.assertEqual(dlccheck.installed_state(self.data), ([], []))

    def test_a_folder_reinstall_that_stops_is_seen(self):
        """A file of the old pack is in use: it stays, and the new folder cannot take its place."""
        name = "DEADBEEF" * 5 + "4D"
        self.folder(self.packs, name=name)
        self.header(name)
        self.folder(self.root / "src", name=name)
        with mock.patch.object(installer.install_dlc.os, "replace", side_effect=PermissionError(13, "in use")), \
                mock.patch.object(installer.install_dlc.shutil, "rmtree"), self.assertRaises(OSError):
            installer.install_dlc.install_folder(str(self.root / "src" / name), name, None, str(self.data))
        self.assertIn(name, dlccheck.installed_state(self.data)[1])


class AtPlay(Fixture):
    def test_known_bad_copy_already_installed_is_found(self):
        self.folder(self.root / DLC / "00000002", damaged())
        problems = dlccheck.installed_problems(self.root)
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0][0], RALLY)
        self.assertIn(ZIP, problems[0][1])
        self.assertEqual(problems[0][2], "Kettle Hills stage 1 crashes")

    def test_missing_or_short_files_are_found(self):
        self.folder(self.root / DLC / "00000002", GOOD[:8000], offer=False)
        problems = dlccheck.installed_problems(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("are missing or of another size", problems[0][1])

    def test_intact_and_unknown_packages_pass(self):
        self.folder(self.root / DLC / "00000002")
        self.folder(self.root / DLC / "00000002", damaged(), name="DEADBEEF")
        self.assertEqual(dlccheck.installed_problems(self.root), [])
        self.assertEqual(dlccheck.installed_problems(self.root / "nothing-here"), [])

    def test_play_warns(self):
        cfg = Config(self.root / "launcher.json")
        home = self.root / "home"
        cfg.advanced["data_root"] = str(home)
        (home / "runtime" / "update").mkdir(parents=True)
        self.folder(home / DLC / "00000002", damaged())
        header = home / DLC / "Headers" / "00000002" / (RALLY + ".header")
        header.parent.mkdir(parents=True)
        header.write_bytes(b"h" * 0x344)
        install = game.GameInstall(home / "runtime", home / "runtime" / game.EXE)
        notes = game.content_warnings(cfg, install, home, home)
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("Your Rally Expansion Pack is damaged", notes[0])
        self.assertIn("(Kettle Hills stage 1 crashes)", notes[0])
        self.assertIn("intact copy of its package file", notes[0])


class CrashReport(Fixture):
    def test_known_bad_stream_names_the_pack(self):
        text = dlccheck.short_read_summary(["noise"] + ZIPREAD)
        self.assertIn("32768 of 81792 bytes", text)
        self.assertIn("known damaged copy of the Rally Expansion Pack", text)
        self.assertIn(ZIP, text)

    def test_other_short_read_is_still_explained(self):
        text = dlccheck.short_read_summary([ZIPREAD[0]])
        self.assertIn("damaged game or DLC file", text)
        self.assertNotIn("Rally", text)

    def test_no_short_read_no_section(self):
        self.assertIsNone(dlccheck.short_read_summary([ZIPREAD[2]]))

    def test_report_has_the_section(self):
        plan = mock.Mock()
        with mock.patch.object(crash_report.game, "log_path_of", return_value=self.root / "forza.log"), \
                mock.patch.object(crash_report.game, "log_is_current", return_value=True), \
                mock.patch.object(crash_report.game, "read_log_tail", return_value=ZIPREAD), \
                mock.patch.object(crash_report.game, "game_version", return_value="test"):
            (self.root / "forza.log").write_text("\n".join(ZIPREAD))
            report = crash_report.collect(plan, 134, {
                "private": (), "pc": {"cpu": "c", "ram": "r", "vram": "v"}, "gpu": "g", "settings": {},
                "online": "offline", "profile": "xenia", "packaging": "Source"})
        self.assertIn("## Damaged game file", report.body)
        self.assertIn("Rally Expansion Pack", report.body)


class ShippedList(unittest.TestCase):
    """data/dlc-4D5309C9.json as shipped (tools/dlc_manifest.py)."""

    def test_rally_pack_and_its_known_bad_copy(self):
        files, damage = dlccheck._load(str(Path(dlccheck.__file__).parent / "data" / "dlc-4D5309C9.json"))
        self.assertIn(RALLY, files)
        _path, size, digest = files[RALLY][ZIP.lower()]
        self.assertEqual(size, 484262732)
        self.assertRegex(digest, "^[0-9a-f]{40}$")
        region = damage[RALLY][ZIP][0]
        # the 12 blocks a bad copy has wrong: file blocks 22339-22350 (#86)
        self.assertEqual((region["offset"], region["size"]), (22339 * 4096, 12 * 4096))
        self.assertEqual(region["zipread_crc"], "e4eba1e0")
        for name, entries in files.items():
            self.assertIn(name, installer.install_dlc.KNOWN_NAMES)
            for _key, (_p, sz, sha) in entries.items():
                self.assertGreaterEqual(sz, 0)
                self.assertRegex(sha, "^[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
