"""Stage only the SDL3 controller runtime and its license for the launcher.

Used by standalone build and test jobs. Flatpak supplies the same pinned source
through flatpak-builder's checked archive. The launcher itself never downloads SDL.
"""
import argparse
import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path


VERSION = "3.4.22"
RELEASE = f"https://github.com/libsdl-org/SDL/releases/download/release-{VERSION}/"
WINDOWS = f"SDL3-{VERSION}-win32-x64.zip"
SOURCE = f"SDL3-{VERSION}.tar.gz"
CHECKSUMS = {
    WINDOWS: "274a51d063f1e66dc4a529af80e52e5f9de382be3f045b84f0560d76b277f417",
    SOURCE: "60311d7eb782ba4db8dcf29c01c25e04071973a464a31dd96016dcdbe3ec9427",
}
DEST = Path(__file__).resolve().parents[1] / "forza_launcher" / "_sdl3"


def verify(archive, name):
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != CHECKSUMS[name]:
        raise ValueError(f"SHA-256 mismatch for {name}")
    return archive


def archive_for(work, name, archives):
    if archives is not None:
        return verify(archives / name, name)
    path = work / name
    with urllib.request.urlopen(RELEASE + name, timeout=60) as response, path.open("wb") as stream:
        shutil.copyfileobj(response, stream)
    return verify(path, name)


def build_linux(source, work, jobs):
    build = work / "build"
    subprocess.run([
        "cmake", "-S", str(source), "-B", str(build), "-DCMAKE_BUILD_TYPE=Release",
        "-DSDL_SHARED=ON", "-DSDL_STATIC=OFF", "-DSDL_AUDIO=OFF", "-DSDL_VIDEO=OFF",
        "-DSDL_GPU=OFF", "-DSDL_RENDER=OFF", "-DSDL_CAMERA=OFF", "-DSDL_TEST_LIBRARY=OFF",
        "-DSDL_TESTS=OFF", "-DSDL_UNIX_CONSOLE_BUILD=ON",
    ], check=True)
    subprocess.run(["cmake", "--build", str(build), "--target", "SDL3-shared",
                    "--parallel", str(jobs)], check=True)
    return build / "libSDL3.so.0"


def stage(dest, archives=None, source=None, jobs=2):
    with tempfile.TemporaryDirectory(prefix="forza-launcher-sdl3-") as temp:
        work = Path(temp)
        if sys.platform == "win32":
            if source is not None:
                raise ValueError("--source is for the Flatpak Linux build")
            with zipfile.ZipFile(archive_for(work, WINDOWS, archives)) as z:
                for name in ("SDL3.dll", "LICENSE.txt"):
                    (work / name).write_bytes(z.read(name))
            library, license_file = work / "SDL3.dll", work / "LICENSE.txt"
        elif sys.platform == "linux":
            if source is None:
                with tarfile.open(archive_for(work, SOURCE, archives)) as t:
                    t.extractall(work, filter="data")
                source = work / f"SDL3-{VERSION}"
            library, license_file = build_linux(source, work, jobs), source / "LICENSE.txt"
        else:
            raise ValueError("SDL3 staging supports Windows x64 and Linux. Use a system SDL3 for source runs.")
        dest.mkdir(parents=True, exist_ok=True)
        for file in (library, license_file):
            shutil.copyfile(file, dest / file.name)
        print(f"Staged SDL3 {VERSION}: {dest / library.name}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dest", type=Path, default=DEST)
    inputs = p.add_mutually_exclusive_group()
    inputs.add_argument("--archives", type=Path, help="Use release archives already downloaded")
    inputs.add_argument("--source", type=Path, help="Use source already verified by flatpak-builder")
    p.add_argument("--jobs", type=int, default=2)
    args = p.parse_args()
    stage(args.dest, args.archives, args.source, args.jobs)
