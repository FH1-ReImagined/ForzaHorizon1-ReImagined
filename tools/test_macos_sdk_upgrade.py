"""Exercise a source upgrade with a local ReIGlue mirror and initialized SDL, MoltenVK and FFmpeg submodules."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
BUILDER = Path("tools/build_rexglue_sdk.sh")
PATCHES = Path("patches/macos-sdk")
IMAGE = Path("MoltenVK/MoltenVK/GPUObjects/MVKImage.mm")


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def verify(mirror, work):
    legacy = work / "previous"
    (legacy / "tools").mkdir(parents=True)
    shutil.copy(ROOT / BUILDER, legacy / BUILDER)
    shutil.copytree(ROOT / PATCHES, legacy / PATCHES)
    shutil.rmtree(legacy / PATCHES / "reiglue")
    series = sorted((legacy / PATCHES / "moltenvk").glob("*.patch"))
    if len(series) < 2:
        raise ValueError("Need an earlier and a later MoltenVK patch")
    # The previous launcher distributed the first patch in the series.
    for patch in series[1:]:
        patch.unlink()

    source = work / "source"
    config = work / "gitconfig"
    for dep in ("sdl3", "moltenvk", "FFmpeg"):
        rel = "thirdparty/" + dep
        url = git(mirror, "config", "-f", ".gitmodules", "--get", "submodule." + rel + ".url")
        if not (mirror / rel / ".git").exists():
            raise ValueError(f"Initialize {rel} in the ReIGlue mirror")
        subprocess.run(["git", "config", "--file", config, "--add", "url." + str(mirror / rel) + ".insteadOf", url], check=True)
        subprocess.run(["git", "config", "--file", config, "--add", "submodule.active", rel], check=True)
    env = dict(os.environ, REXSDK_SRC=str(source), REIGLUE_URL=str(mirror), REXSDK_MACOS="1",
               REIGLUE_DEV="0", GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file")

    def prepare(project, rejected=None):
        cmd = ["/bin/bash", project / BUILDER, "--source-only"]
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=240)
        if rejected is None:
            result.check_returncode()
        elif result.returncode == 0 or rejected not in result.stderr:
            raise AssertionError(f"Expected the builder to preserve {rejected!r}. {result.stderr}")

    prepare(legacy)
    mvk = source / "thirdparty/moltenvk"
    image = mvk / IMAGE
    original = image.read_bytes()
    original_mode = image.stat().st_mode
    previous_index = git(mvk, "write-tree")
    scratch = mvk / "unrelated-note"
    scratch.write_text("keep this file\n")

    collision = source / "tests/mac_guest_ticks_test.cpp"
    assert not collision.exists()
    collision.write_text("// local test with the same filename\n")
    prepare(ROOT, "local changes in tests/mac_guest_ticks_test.cpp")
    assert collision.read_text() == "// local test with the same filename\n"
    collision.unlink()

    edited = original + b"\n// local source edit\n"
    image.write_bytes(edited)
    prepare(ROOT, "local changes in " + str(IMAGE))
    assert image.read_bytes() == edited and git(mvk, "write-tree") == previous_index
    git(mvk, "add", "--", str(IMAGE))
    staged = git(mvk, "write-tree")
    prepare(ROOT, "staged changes in " + str(IMAGE))
    assert image.read_bytes() == edited and git(mvk, "write-tree") == staged
    git(mvk, "restore", "--staged", "--", str(IMAGE))
    image.write_bytes(original)
    image.chmod(original_mode | 0o100)
    prepare(ROOT, "local changes in " + str(IMAGE))
    image.chmod(original_mode)

    prepare(ROOT)
    upgraded = image.read_bytes()
    assert upgraded != original and git(mvk, "write-tree") == previous_index
    mtime = image.stat().st_mtime_ns
    prepare(ROOT)
    assert image.read_bytes() == upgraded and image.stat().st_mtime_ns == mtime
    assert scratch.read_text() == "keep this file\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mirror", type=Path, help="local ReIGlue source checkout")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fh1-sdk-upgrade-") as tmp:
        verify(args.mirror.resolve(), Path(tmp))
    print("SDK upgrade and repeat succeeded. Local source, mode and staged edits were preserved.")
