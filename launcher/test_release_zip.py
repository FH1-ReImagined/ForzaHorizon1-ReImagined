"""The portable Windows zip and recomplauncher.json (#1012, #786): the manifest follows RecompLauncher's
documented format and our own --prepare, the zip is the installer's folder plus two files and comes out the
same byte for byte, and the installer's payload and the Linux and Flatpak names are what they were."""
import json
import os
import re
import runpy
import shutil
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PACKAGING = HERE / "packaging"
sys.path.insert(0, str(HERE))

from forza_launcher import TITLE_ID, datafolder, paths, pins, prepare, updater  # noqa: E402

MANIFEST = json.loads((PACKAGING / "recomplauncher.json").read_text(encoding="utf-8"))
make_zip = runpy.run_path(str(PACKAGING / "make_zip.py"))

TOP = "ForzaHorizon1-ReImagined"
# The release asset RecompLauncher's listing names by a pattern: fixed from the first release that has it.
ZIP_NAME = re.compile(r"^ForzaHorizon1-ReImagined-(?P<version>[0-9A-Za-z.+-]+)-Windows-x64\.zip$")
# RecompLauncher's top-level fields (docs/recomplauncher.schema.json of their repository, 2026-12-07).
KNOWN_FIELDS = {"$schema", "format", "name", "repo", "inputs", "game", "start", "prepare", "config", "folders",
                "exit_codes", "settings", "groups", "saves", "android_saves", "android_saves_shared", "games",
                "looks", "mods", "actions", "system", "retroachievements"}
# Places outside {install} and {data}: their Developer tab shows a path with one of these as an error.
OUTSIDE = ("{home}", "{local}", "{config}", "{documents}", "{appdata}")


def placeholders_filled(args, values):
    return [re.sub(r"\{input:([^}]+)\}", lambda m: values[m.group(1)], a) for a in args]


def manifest_paths():
    """Every string in the manifest that names a place the game or its setup step writes to or reads."""
    found = list(MANIFEST.get("saves", []))
    found += MANIFEST["prepare"].get("done", [])
    found += [p["path"] for places in MANIFEST.get("folders", {}).values() for p in places]
    for part in (MANIFEST["start"], MANIFEST["prepare"]):
        found += part.get("args", []) + list(part.get("env", {}).values())
    for option in MANIFEST["prepare"].get("options", []):
        found += option.get("args", [])
    return found


class Manifest(unittest.TestCase):
    def test_format_and_project(self):
        self.assertEqual(MANIFEST["format"], 1)
        self.assertEqual(MANIFEST["$schema"], "https://recomplauncher.com/schema/recomplauncher.json")
        self.assertEqual(MANIFEST["repo"], "FH1-ReImagined/ForzaHorizon1-ReImagined")
        self.assertLessEqual(set(MANIFEST), KNOWN_FIELDS)
        self.assertNotIn("game", MANIFEST, "the top-level game field is deprecated: inputs has the copy")

    def test_inputs(self):
        inputs = {i["id"]: i for i in MANIFEST["inputs"]}
        self.assertEqual(len(inputs), len(MANIFEST["inputs"]))
        game, update = inputs["game"], inputs["update"]
        self.assertEqual(game.get("role", "game"), "game")
        self.assertFalse(game.get("optional", False))
        self.assertEqual(game["check"], {"ids": [TITLE_ID]})
        # RecompLauncher refuses a title update picked as the game, and takes it in an input of role update
        self.assertEqual(update["role"], "update")
        self.assertTrue(update["optional"])
        for i in inputs.values():
            self.assertTrue(i["label"].strip())
            self.assertEqual({f["type"] for f in i["formats"]}, {"file", "folder"})

    def test_help_never_sends_the_player_to_a_launchers_game_folder(self):
        # with keeps_copy, RecompLauncher's Free Up Space removes the picked copy: never another launcher's game
        for i in MANIFEST["inputs"]:
            text = i["label"] + " " + i.get("help", "")
            for place in ("LOCALAPPDATA", "ForzaReImagined", ".local/share/forza", "Documents\\forza", "game folder it"):
                self.assertNotIn(place, text, i["id"])

    def test_inputs_are_what_prepare_names_in_wrong_input_lines(self):
        source = (HERE / "forza_launcher" / "prepare.py").read_text(encoding="utf-8")
        named = set(re.findall(r'wrong_input\("([a-z]+)"', source))
        self.assertEqual(named, {i["id"] for i in MANIFEST["inputs"]})
        self.assertTrue(prepare.LINE_WRONG_INPUT.startswith("wrong-input {what} "))

    def test_each_input_is_one_argument(self):
        # With keeps_copy (and for a skipped optional input) RecompLauncher leaves out every argument that has the
        # input in it: the flag and the file must be one argument, never "--game", "{input:game}".
        ids = {i["id"] for i in MANIFEST["inputs"]}
        used = set()
        for arg in MANIFEST["prepare"]["args"] + MANIFEST["start"].get("args", []):
            tokens = re.findall(r"\{input:([^}]+)\}", arg)
            if not tokens:
                continue
            self.assertRegex(arg, r"^--[a-z-]+=\{input:[A-Za-z0-9_-]+\}$")
            used.update(tokens)
        self.assertEqual(used, ids)
        self.assertNotIn("{input:", json.dumps(MANIFEST["start"]), "Play needs no copy: the game is kept in {data}")

    def test_prepare_takes_every_form_of_its_arguments(self):
        args = MANIFEST["prepare"]["args"]
        self.assertEqual(args[0], "--prepare")          # cli.main hands the rest to prepare.main
        rest = args[1:]
        option = MANIFEST["prepare"]["options"][0]["args"]
        full = placeholders_filled(rest, {"game": "C:/My Games/FH1.iso", "update": "C:/TU/tu4"})
        a = prepare.parse(full + option)
        self.assertEqual((a.game, a.title_update, a.accept_microsoft_license),
                         ("C:/My Games/FH1.iso", "C:/TU/tu4", True))
        # the copy gone (keeps_copy) and no title update picked: both arguments are left out, and prepare then
        # uses the game and the Title Update 4 it kept
        bare = [x for x in rest if "{input:" not in x]
        self.assertEqual(bare, [])
        a = prepare.parse(bare)
        self.assertEqual((a.game, a.title_update, a.base, a.accept_microsoft_license), ("", "", False, False))

    def test_done_file_and_build_folder_are_prepares(self):
        prep = MANIFEST["prepare"]
        self.assertEqual(prep["done"], ["{data}/" + prepare.PREPARED])
        self.assertTrue(prep["keeps_copy"])
        self.assertEqual(MANIFEST["folders"]["game"][0]["path"], "{data}/" + prepare.GAME)

    def test_programs_are_the_launcher(self):
        spec = (HERE / "forza-launcher.spec").read_text(encoding="utf-8")
        self.assertIn('name="forza-launcher"', spec)
        for part in (MANIFEST["start"], MANIFEST["prepare"]):
            self.assertEqual(part["program"], ["forza-launcher.exe", "forza-launcher"])
        self.assertNotIn("args", MANIFEST["start"], "Play starts the launcher, which finds its data folder itself")

    def test_microsoft_option(self):
        (option,) = MANIFEST["prepare"]["options"]
        self.assertEqual(option["args"], ["--accept-microsoft-license"])
        self.assertEqual(option["os"], ["windows"])
        self.assertTrue(option["required"])
        self.assertEqual(option["license"]["url"], pins.MS_LICENSE_URL)
        # exit 4's last line names the tick as the player sees it
        self.assertIn(f'"{option["label"]}"', prepare.LINE_LICENSE)

    def test_saves_are_the_save_folder_only(self):
        self.assertEqual(MANIFEST["saves"], ["{data}/" + datafolder.PROFILE_DIR + "/" + TITLE_ID])
        text = json.dumps(MANIFEST).lower()
        self.assertNotIn("live_identity", text)
        self.assertNotIn("relaunch_launch_data", text)
        for save in MANIFEST["saves"]:
            # never the data folder itself, nor the folder the game keeps the online identity in
            self.assertNotIn(save.rstrip("/"), ("{data}", "{install}", "{data}/" + TITLE_ID, "{data}/user"))
            self.assertNotIn("*", save)

    def test_every_path_stays_in_install_or_data(self):
        for value in manifest_paths():
            for place in OUTSIDE:
                self.assertNotIn(place, value)
            self.assertNotIn("..", re.split(r"[/\\]", value), value)
            if value.startswith("{"):
                self.assertTrue(value.startswith(("{install}", "{data}", "{input:")), value)
        for value in MANIFEST["saves"] + MANIFEST["prepare"]["done"]:
            self.assertTrue(value.startswith("{data}/"), value)

    def test_portable_file(self):
        self.assertEqual(paths.PORTABLE_FILE, "portable.txt")
        self.assertEqual(paths.PORTABLE_DIR, "recompdata")
        text = (PACKAGING / "portable.txt").read_text(encoding="utf-8")
        self.assertIn("recompdata", text)
        text.encode("ascii")


class Release(unittest.TestCase):
    def setUp(self):
        self.workflow = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

    def test_zip_name(self):
        names = set(re.findall(r"ForzaHorizon1-ReImagined-\$env:VERSION-Windows-x64\.zip", self.workflow))
        self.assertEqual(names, {"ForzaHorizon1-ReImagined-$env:VERSION-Windows-x64.zip"})
        for version in ("0.4.4", "1.0.0", "0.0.0-dev.abc1234"):
            name = f"ForzaHorizon1-ReImagined-{version}-Windows-x64.zip"
            self.assertEqual(ZIP_NAME.match(name)["version"], version)
        self.assertIsNone(ZIP_NAME.match("ForzaHorizon1-ReImagined-Setup-0.4.4.exe"))

    def test_installed_launchers_never_take_the_zip(self):
        name = "ForzaHorizon1-ReImagined-0.4.4-Windows-x64.zip"
        zip_only = updater.Release("v0.4.4", (updater.Asset(name, "https://example.invalid/" + name, "", 1),))
        self.assertIsNone(zip_only.asset_for("win32"))
        self.assertIsNone(zip_only.asset_for("linux"))

    def test_other_asset_names_unchanged(self):
        for name in ("ForzaHorizon1-ReImagined-Setup-${{ env.VERSION }}.exe",
                     "ForzaHorizon1-ReImagined-windows-files-$env:VERSION.json",
                     "ForzaHorizon1-ReImagined-x86_64.flatpak"):
            self.assertIn(name, self.workflow)
        make = (PACKAGING / "make_package.py").read_text(encoding="utf-8")
        self.assertIn('f"{name}-linux-x86_64.tar.gz"', make)

    def test_zip_is_in_the_windows_artifact(self):
        job = self.workflow.split("\n  launcher-windows:")[1].split("\n  installer-test:")[0]
        artifact = job.split("name: launcher-windows\n")[1]
        self.assertTrue("installer/*-Windows-x64.zip" in artifact, "the zip is not in the launcher-windows artifact")
        self.assertTrue("make_zip.py" in job, "launcher-windows does not run make_zip.py")
        # after the payload manifest and the signed launcher are in the folder
        self.assertLess(job.index("windows_build_manifest.py"), job.index("make_zip.py"))
        self.assertLess(job.index("Put the signed launcher"), job.index("make_zip.py"))
        test = self.workflow.split("\n  installer-test:")[1].split("\n  flatpak:")[0]
        self.assertTrue("test_portable_zip.ps1" in test, "installer-test does not check the zip")
        self.assertTrue("test_installer.ps1 -Setup $exe -Signature $signature" in test)


def fake_repo(base: Path) -> Path:
    """A repository with just what make_package.py copies (no game, no real sources)."""
    repo = base / "repo"
    files = ["LICENSE", "NOTICE.md", "PRIVACY.md", "forza-recomp/CMakeLists.txt", "forza-recomp/src/main.cpp",
             "tools/cmake/windows-native-clang-cl.cmake", "docs/images/logo.png",
             "server/forza_live_server.py", "server/LICENSE", "server/forza_live/__init__.py"]
    from forza_launcher import builder
    files += ["tools/" + f for f in (*builder.NATIVE_MENU_FILES, *builder.NATIVE_TUNING_FILES)]
    for name in files:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic " + name.encode())
    return repo


def package(base: Path, platform: str, tar=False) -> Path:
    module = runpy.run_path(str(PACKAGING / "make_package.py"))
    module["main"].__globals__["REPO"] = fake_repo(base) if not (base / "repo").exists() else base / "repo"
    dist = base / f"dist-{platform}"
    (dist / "_internal").mkdir(parents=True, exist_ok=True)
    exe = "forza-launcher.exe" if platform == "windows" else "forza-launcher"
    (dist / exe).write_bytes(b"synthetic launcher")
    (dist / "_internal" / "python312.dll").write_bytes(b"synthetic runtime" * 100)
    overlay = base / "overlay.tar.gz"
    overlay.write_bytes(b"synthetic overlay")
    out = base / f"out-{platform}"
    argv = ["make_package.py", "--platform", platform, "--pyinstaller-dist", str(dist), "--overlay", str(overlay),
            "--out", str(out), "--version", "1.2.3"] + (["--tar"] if tar else [])
    with mock.patch.object(sys, "argv", argv), mock.patch("sys.stdout"), mock.patch("sys.stderr"):
        module["main"]()
    return out


def tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


class Packages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_linux_tar_has_the_manifest_and_no_portable_file(self):
        out = package(self.base, "linux", tar=True)
        stage = out / TOP
        self.assertEqual((stage / "recomplauncher.json").read_bytes(), (PACKAGING / "recomplauncher.json").read_bytes())
        self.assertFalse((stage / "portable.txt").exists())
        self.assertFalse((stage / "recompdata").exists())
        with tarfile.open(out / f"{TOP}-linux-x86_64.tar.gz") as t:
            names = set(t.getnames())
        self.assertIn(f"{TOP}/recomplauncher.json", names)
        self.assertIn(f"{TOP}/forza-launcher", names)
        self.assertIn(f"{TOP}/install_files.sh", names)
        self.assertFalse(any(n.endswith(("/portable.txt", "/live_identity.txt")) or "/recompdata" in n
                             for n in names))

    def test_windows_installer_payload_has_neither_file(self):
        stage = package(self.base, "windows") / TOP
        self.assertTrue((stage / "forza-launcher.exe").is_file())
        for name in ("recomplauncher.json", "portable.txt", "recompdata", "install.sh"):
            self.assertFalse((stage / name).exists(), name)

    def test_windows_payload_is_the_shared_part_only(self):
        # The Windows stage is Setup's payload: the same files as before the manifest existed, i.e. the Linux
        # stage's shared part, with no file of the RecompLauncher support in it.
        win = tree(package(self.base, "windows") / TOP)
        linux = tree(package(self.base, "linux") / TOP)
        linux_only = {"install.sh", "uninstall.sh", "install_files.sh", "forza-reimagined.desktop", "forza-reimagined.png",
                      "recomplauncher.json", "forza-launcher"}
        self.assertEqual(set(win) - {"forza-launcher.exe", "sdk-overlay/rexglue-overlay-windows-amd64.tar.gz"},
                         set(linux) - linux_only - {"sdk-overlay/rexglue-overlay-linux-amd64.tar.gz"})


class Zip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.stage = package(self.base, "windows") / TOP
        (self.stage / "windows-build-manifest.json").write_text("{}\n", encoding="utf-8")
        (self.stage / "_internal" / "empty").mkdir()

    def zip(self, name="a.zip", **kw):
        return make_zip["make_zip"](self.stage, self.base / name, PACKAGING / "recomplauncher.json",
                                    PACKAGING / "portable.txt", **kw)

    def test_layout(self):
        with zipfile.ZipFile(self.zip()) as z:
            infos = z.infolist()
            names = [i.filename for i in infos]
            self.assertEqual(names, sorted(names))
            self.assertTrue(all(n.startswith(TOP + "/") for n in names))
            self.assertEqual(z.read(f"{TOP}/recomplauncher.json"), (PACKAGING / "recomplauncher.json").read_bytes())
            self.assertEqual(z.read(f"{TOP}/portable.txt"), (PACKAGING / "portable.txt").read_bytes())
            files = {n[len(TOP) + 1:]: z.read(n) for n in names if not n.endswith("/")}
            self.assertIn(f"{TOP}/_internal/empty/", names)
            for i in infos:
                self.assertEqual(i.date_time, (2000, 1, 1, 0, 0, 0))
                self.assertEqual(i.create_system, 3)
                self.assertEqual(i.external_attr >> 16 & 0o777, 0o755 if i.is_dir() else 0o644)
        # the installer's folder, the same bytes, plus the two files
        stage = tree(self.stage)
        self.assertEqual({k: v for k, v in files.items() if k not in ("recomplauncher.json", "portable.txt")}, stage)
        self.assertFalse(any("recompdata" in n or n.endswith("live_identity.txt") for n in files))

    def test_same_bytes_every_time(self):
        first = self.zip("first.zip").read_bytes()
        # other file times and another time zone: the same zip
        for p in self.stage.rglob("*"):
            os.utime(p, (1_700_000_000, 1_700_000_000))
        with mock.patch.dict(os.environ, {"TZ": "Pacific/Kiritimati"}):
            tzset = getattr(time, "tzset", lambda: None)
            tzset()
            try:
                second = self.zip("second.zip").read_bytes()
            finally:
                os.environ.pop("TZ", None)
        getattr(time, "tzset", lambda: None)()
        self.assertEqual(first, second)
        self.assertNotEqual(first, self.zip("other-time.zip", epoch=1_800_000_000).read_bytes())

    def test_source_date_epoch(self):
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1764547200"}):
            path = self.zip()
        with zipfile.ZipFile(path) as z:
            self.assertEqual(z.infolist()[0].date_time, (2025, 12, 1, 0, 0, 0))

    def test_never_the_identity_or_a_data_folder(self):
        for rel in ("live_identity.txt", "_internal/LIVE_IDENTITY.TXT", "recompdata/config/launcher.json",
                    "install_options.json"):
            path = self.stage / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
            with self.assertRaises(make_zip["ZipError"], msg=rel):
                self.zip()
            top = self.stage / Path(rel).parts[0]
            if top.is_dir() and top.name != "_internal":
                shutil.rmtree(top)
            else:
                path.unlink()
        self.zip()

    def test_the_two_files_never_come_from_the_stage(self):
        for name in ("recomplauncher.json", "portable.txt"):
            (self.stage / name).write_text("x")
            with self.assertRaisesRegex(make_zip["ZipError"], "installer"):
                self.zip()
            (self.stage / name).unlink()

    @unittest.skipIf(os.name == "nt", "symbolic links need a privilege on Windows")
    def test_links_are_refused(self):
        (self.stage / "shortcut").symlink_to(self.stage / "README.txt")
        with self.assertRaisesRegex(make_zip["ZipError"], r"^shortcut is a link"):
            self.zip()

    def test_made_on_is_the_same_on_every_system(self):
        # zipfile writes "made on" from the system it runs on (Windows 0, others 3): make it 0 here, on any system
        made_on = zipfile.ZipInfo.__init__

        def windows_default(zi, *args, **kw):
            made_on(zi, *args, **kw)
            zi.create_system = 0

        with mock.patch.object(zipfile.ZipInfo, "__init__", windows_default):
            path = self.zip()
        with zipfile.ZipFile(path) as z:
            self.assertEqual({i.create_system for i in z.infolist()}, {3})

    def test_leaves_no_part_file(self):
        (self.stage / "live_identity.txt").write_text("x")
        with self.assertRaises(make_zip["ZipError"]):
            self.zip("x.zip")
        self.assertEqual(sorted(p.name for p in self.base.glob("x.zip*")), [])

    def test_command_line(self):
        out = self.base / "cli" / "ForzaHorizon1-ReImagined-1.2.3-Windows-x64.zip"
        with mock.patch("sys.stdout"):
            make_zip["main"]([str(self.stage), str(out), "--json", str(PACKAGING / "recomplauncher.json"),
                              "--portable", str(PACKAGING / "portable.txt")])
        self.assertTrue(zipfile.is_zipfile(out))
        self.assertEqual(out.read_bytes(), self.zip("same.zip").read_bytes())


if __name__ == "__main__":
    unittest.main()
