"""tools/run_regpu_wine.sh run, against a stub Wine (no Proton, no game): Unix paths reach the
game as Wine Z: paths in both flag forms and in the test variables; relative values of path flags
and variables are read from the folder the script was started in; Windows paths and other flags
pass unchanged; and a relative REGPU_WINE_DIR, REGPU_WINE_LOG_DIR or FORZA_DIST still works after
the script changes into the game folder. Run: python tools/test_run_regpu_wine.py"""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent / "run_regpu_wine.sh"

# Records what Wine would have been given: its folder, its arguments and the variables the
# wrapper sets, one "key=value" per line.
STUB_WINE = """#!/usr/bin/env bash
{
  echo "cwd=$PWD"
  for a in "$@"; do echo "arg=$a"; done
  for v in WINEPREFIX REGPU_LOG_DIR FORZA_AUTOPRESS_FIFO RECOMP_PERF_CSV; do echo "$v=${!v-}"; done
} > "$STUB_OUT"
"""


def win(path):
    return "Z:" + str(path).replace("/", "\\")


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class RunRegpuWine(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="regpu-wine-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.wine_dir = self.tmp / "wine dir"
        stub = self.wine_dir / "proton" / "files" / "bin" / "wine"
        stub.parent.mkdir(parents=True)
        stub.write_text(STUB_WINE)
        stub.chmod(0o755)
        self.dist = self.tmp / "dist"
        self.dist.mkdir()
        (self.dist / "forza.exe").write_bytes(b"")
        (self.dist / "d3dcompiler_47.dll").write_bytes(b"")
        self.out = self.tmp / "wine.txt"

    def run_script(self, args, cwd=None, **env):
        full = dict(os.environ, HOME=str(self.tmp), STUB_OUT=str(self.out),
                    REGPU_WINE_DIR=str(self.wine_dir), FORZA_DIST=str(self.dist))
        for k in ("REGPU_WINE_LOG_DIR", "FORZA_AUTOPRESS_FIFO", "FORZA_SCREENSHOT_TRIGGER",
                  "FORZA_FRAMEDUMP_DIR", "RECOMP_PERF_CSV"):
            full.pop(k, None)
        full.update(env)
        done = subprocess.run(["bash", str(SCRIPT), "run", *args], cwd=cwd or self.tmp, env=full,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        seen = {"arg": []}
        for line in self.out.read_text().splitlines():
            key, _, value = line.partition("=")
            if key == "arg":
                seen["arg"].append(value)
            else:
                seen[key] = value
        return seen

    def test_equals_form_path_is_converted(self):
        seen = self.run_script(["--game_data_root=/sample game/base"])
        self.assertIn("--game_data_root=Z:\\sample game\\base", seen["arg"])

    def test_split_form_path_is_converted(self):
        seen = self.run_script(["--user_data_root", "/sample profile/data", "--vsync=false"])
        args = seen["arg"]
        i = args.index("--user_data_root")
        self.assertEqual(args[i + 1], "Z:\\sample profile\\data")
        self.assertIn("--vsync=false", args)

    def test_relative_path_flags_are_read_from_the_start_folder(self):
        start = self.tmp / "start"
        start.mkdir()
        seen = self.run_script(["--user_data_root", "my profile", "--game_data_root=rel/game",
                                "--log_level", "info", "--gpu_plugin=regpu"], cwd=start)
        args = seen["arg"]
        self.assertEqual(args[args.index("--user_data_root") + 1], win(start / "my profile"))
        self.assertIn("--game_data_root=" + win(start / "rel/game"), args)
        self.assertEqual(args[args.index("--log_level") + 1], "info")
        self.assertEqual(args.count("--gpu_plugin=regpu"), 2)

    def test_windows_paths_pass_unchanged(self):
        seen = self.run_script(["--user_data_root=C:\\profile", "--log_file", "Z:\\x\\forza.log"],
                               FORZA_AUTOPRESS_FIFO="Z:\\run\\in.txt")
        args = seen["arg"]
        self.assertIn("--user_data_root=C:\\profile", args)
        self.assertEqual(args[args.index("--log_file") + 1], "Z:\\x\\forza.log")
        self.assertEqual(seen["FORZA_AUTOPRESS_FIFO"], "Z:\\run\\in.txt")

    def test_relative_wine_dir_and_logs(self):
        seen = self.run_script([], cwd=self.tmp, REGPU_WINE_DIR="wine dir",
                               REGPU_WINE_LOG_DIR="logs", FORZA_DIST="dist")
        self.assertEqual(seen["cwd"], str(self.dist))
        self.assertEqual(seen["WINEPREFIX"], str(self.wine_dir / "pfx"))
        self.assertEqual(seen["REGPU_LOG_DIR"], win(self.tmp / "logs"))
        self.assertTrue((self.tmp / "logs").is_dir())

    def test_variables_are_converted(self):
        seen = self.run_script([], cwd=self.tmp, FORZA_AUTOPRESS_FIFO="/run/x/in.txt",
                               RECOMP_PERF_CSV="perf.csv")
        self.assertEqual(seen["FORZA_AUTOPRESS_FIFO"], "Z:\\run\\x\\in.txt")
        self.assertEqual(seen["RECOMP_PERF_CSV"], win(self.tmp / "perf.csv"))

    def test_vulkan_backend(self):
        seen = self.run_script(["--vulkan"])
        self.assertEqual(seen["arg"][:2], ["./forza.exe", "--gpu_backend=vulkan"])


if __name__ == "__main__":
    unittest.main()
