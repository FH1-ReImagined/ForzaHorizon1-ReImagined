#!/usr/bin/env python3
"""Write the portable Windows zip of a release (#1012, #786):

  ForzaHorizon1-ReImagined-<version>-Windows-x64.zip
    ForzaHorizon1-ReImagined/          one folder on top
      recomplauncher.json              how RecompLauncher sets up and starts this copy
      portable.txt                     this copy keeps its data in recompdata next to it
      forza-launcher.exe, _internal/, project/, server/, sdk-overlay/, licenses/, README.txt,
      windows-build-manifest.json      the installer's payload, the same bytes (the staged folder)

  make_zip.py STAGE OUTFILE --json FILE --portable FILE [--epoch SECONDS]

STAGE is the folder Setup installs (out/ForzaHorizon1-ReImagined after the Installer step). It is only read:
the two extra files go into the zip, never into STAGE, so Setup's payload stays as it is.

Everything but the compressed data is fixed: names sorted, one time for every entry (--epoch, else
SOURCE_DATE_EPOCH, else 2000-01-01, written as UTC), fixed permissions (folders 755, files 644) and the same
"made on" system on every PC. The compressed data comes from the zlib that Python uses, so the zip is the same,
byte for byte, when made again from the same files with the same Python and zlib (release.yml makes it twice in
one job and compares). Another zlib (zlib-ng, say) may compress differently; the unpacked files are the same.
"""
import argparse
import os
import shutil
import stat
import sys
import time
import zipfile
from pathlib import Path

TOP = "ForzaHorizon1-ReImagined"
JSON_NAME = "recomplauncher.json"
PORTABLE_NAME = "portable.txt"
DEFAULT_EPOCH = 946684800          # 2000-01-01 00:00:00 UTC
DOS_EPOCH = 315532800              # 1980-01-01 00:00:00 UTC, the oldest time a zip can hold
# Never in the zip: the player's online identity (its private key), a data folder, and what only Setup makes.
NEVER = {"live_identity.txt", "recompdata", "install_options.json"}
FILE_MODE = 0o644
DIR_MODE = 0o755
MSDOS_DIRECTORY = 0x10
UNIX = 3


class ZipError(Exception):
    pass


def entries(stage: Path):
    """(archive name, path or None for a folder) for every file and folder under STAGE, sorted by name.
    Refuses links, junctions and anything that is neither a file nor a folder."""
    found = []
    for dirpath, dirs, files in os.walk(stage, followlinks=False):
        here = Path(dirpath)
        for name in dirs + files:
            path = here / name
            rel = path.relative_to(stage).as_posix()
            if name.lower() in NEVER:
                raise ZipError(f"{rel} must never be in the zip")
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                raise ZipError(f"{rel} is a link; the zip holds plain files only")
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                found.append((rel + "/", None))
            elif stat.S_ISREG(mode):
                found.append((rel, path))
            else:
                raise ZipError(f"{rel} is not a file or a folder")
    for name in (JSON_NAME, PORTABLE_NAME):
        if (stage / name).exists():
            raise ZipError(f"{name} is in {stage}: it would be in the installer too. The zip adds it itself.")
    return found


def info(name: str, when, mode: int, folder: bool) -> zipfile.ZipInfo:
    zi = zipfile.ZipInfo(name, date_time=when)
    zi.create_system = UNIX              # the same on Windows and Linux (zipfile picks it from the OS otherwise)
    zi.external_attr = ((stat.S_IFDIR if folder else stat.S_IFREG) | mode) << 16
    if folder:
        zi.external_attr |= MSDOS_DIRECTORY
        zi.compress_type = zipfile.ZIP_STORED
    else:
        zi.compress_type = zipfile.ZIP_DEFLATED
    return zi


def make_zip(stage, out, json_file, portable_file, epoch=None) -> Path:
    stage, out = Path(stage), Path(out)
    if not stage.is_dir():
        raise ZipError(f"{stage} is not a folder")
    if epoch is None:
        epoch = int(os.environ.get("SOURCE_DATE_EPOCH") or DEFAULT_EPOCH)
    when = time.gmtime(max(int(epoch), DOS_EPOCH))[:6]
    items = [(TOP + "/", None)]
    items += [(f"{TOP}/{rel}", path) for rel, path in entries(stage)]
    items += [(f"{TOP}/{JSON_NAME}", Path(json_file)), (f"{TOP}/{PORTABLE_NAME}", Path(portable_file))]
    items.sort(key=lambda item: item[0])
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    try:
        with zipfile.ZipFile(part, "w", allowZip64=True) as z:
            for name, path in items:
                if path is None:
                    z.writestr(info(name, when, DIR_MODE, True), b"")
                    continue
                zi = info(name, when, FILE_MODE, False)
                zi.file_size = path.stat().st_size      # zipfile decides on ZIP64 from it
                with path.open("rb") as src, z.open(zi, "w") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
        os.replace(part, out)
    finally:
        if part.exists():
            part.unlink()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("stage", help="the staged release folder (what Setup installs)")
    ap.add_argument("out", help="the zip to write")
    ap.add_argument("--json", required=True, help="recomplauncher.json")
    ap.add_argument("--portable", required=True, help="portable.txt")
    ap.add_argument("--epoch", type=int, help="the time of every entry, in seconds (default SOURCE_DATE_EPOCH)")
    a = ap.parse_args(argv)
    try:
        print(make_zip(a.stage, a.out, a.json, a.portable, a.epoch))
    except ZipError as e:
        sys.exit(f"make_zip: {e}")


if __name__ == "__main__":
    main()
