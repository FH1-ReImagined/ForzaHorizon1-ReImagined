"""For the launcher's tests: the usual folders are temporary ones, so a test never reads or writes the settings, the
log, the saves or the Xenia profiles of the person who runs it, nor finds the game built in this checkout, whose
forza.toml a launcher window writes.

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import isolated_home  # noqa: E402,F401

Import it before anything of forza_launcher is used. It is one folder per test process (programs the tests start get it
too), deleted at the end. Even a Config with a path of its own needs it: it reads and writes the in-game graphics file
of the usual data folder (#1249). A test that needs a folder of its own still patches the variables below.
A test that needs a game makes one in a folder of its own (Advanced > game_dir, or game.find_game patched).
HOME stays: the Python packages installed for the user are found there. tools/run_launcher_tests.py fails a test file
that reaches the usual folders."""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="forza-launcher-tests-"))
atexit.register(shutil.rmtree, ROOT, ignore_errors=True)

os.environ.pop("RECOMPLAUNCHER_DATA", None)      # a data folder of its own would be used before all of these
os.environ["FORZA_XENIA_CONTENT"] = str(ROOT / "xenia")      # not there: no Xenia profile is found
os.environ.pop("FORZA_GAME_DIR", None)
# Joined to forza-recomp/out/build (game.candidate_dirs), an absolute path is used as it is: no build is there.
os.environ["FORZA_BUILD"] = str(ROOT / "no-build")
# The Vulkan driver is "unknown", never this PC's own: on one without Vulkan (#1282) Play would ask about it.
os.environ["FORZA_VULKAN_DEVICES"] = '{"error": "not asked in the tests"}'
if os.name == "nt":
    os.environ["APPDATA"] = str(ROOT / "config")
    os.environ["LOCALAPPDATA"] = str(ROOT / "data")
    # Without this folder an install in Documents\forza is used (datafolder.windows_default).
    (ROOT / "data" / "ForzaReImagined").mkdir(parents=True)
else:
    os.environ["XDG_CONFIG_HOME"] = str(ROOT / "config")
    os.environ["XDG_DATA_HOME"] = str(ROOT / "data")
