"""Extracting the player's game package and DLC with tools/xcontent_extract.py and
tools/install_dlc.py (imported as they are; both only read the package)."""
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from . import TITLE_ID, paths
from .fetch import Cancelled  # noqa: F401

paths.ensure_tools_importable()
import install_dlc  # noqa: E402
import xcontent_extract  # noqa: E402
import xiso_extract  # noqa: E402

from . import dlccheck, dlcscan, fan_dlc, xex_reference, xexcheck  # noqa: E402

GOD = 0x7000
# Not copied from a disc image: the console system update the disc carries (tools/xiso_extract.py).
DISC_SKIP = ("$systemupdate",)


class InstallError(Exception):
    pass


def resolve_package(path: str) -> Path:
    """Accepts the package file, its <name>.data folder or one of the DataNNNN files in it (what
    some file pickers end up on), or the 00007000 folder."""
    p = Path(path).expanduser()
    if p.is_file() and p.parent.name.endswith(".data") and re.fullmatch(r"Data\d+", p.name, re.I):
        p = p.parent   # a part of the package: the package is the file next to this folder
    if p.is_dir():
        if p.name.endswith(".data"):
            sibling = p.with_name(p.name[:-5])
            if sibling.is_file():
                return sibling
            raise InstallError(f"Choose the package file itself: the file named {sibling.name}, next to the "
                               f"{p.name} folder (it is missing here).")
        files = [f for f in sorted(p.iterdir()) if f.is_file()
                 and (p / (f.name + ".data")).is_dir()]
        if len(files) == 1:
            return files[0]
        raise InstallError("Choose the package file itself (the file next to its .data folder).")
    if not p.is_file():
        raise InstallError(f"{p} does not exist.")
    return p   # a Games on Demand package or a disc image (extract_game tells which)


def is_disc_image(path: Path) -> bool:
    return path.is_file() and xiso_extract.is_iso(path)


def inspect_package(path: Path):
    """Opens a package; returns (package, header). Errors become InstallError."""
    try:
        pkg = xcontent_extract.open_package(str(path))
    except SystemExit as e:
        raise InstallError(str(e) or "Not an Xbox 360 content package.")
    except Exception as e:  # truncated or foreign file
        raise InstallError(f"Could not read {path.name}: {e}")
    return pkg, pkg.hdr


def free_space(path: Path) -> int:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def open_game(package: str):
    """(package file, opened package or disc, its entries) of the player's copy of the base game: a Games on
    Demand package or a disc image. Raises InstallError for another title, a DLC or title update package, a
    disc without default.xex (disc 2), or a file that cannot be read. Reads only the headers and the file
    list, nothing is extracted."""
    pkg_path = resolve_package(package)
    if is_disc_image(pkg_path):   # a disc image (ISO): the same XDVDFS tree, at the disc's offset
        try:
            pkg = xiso_extract.open_iso(pkg_path)
            entries = [e for e in pkg.entries() if e.path.split("/")[0].lower() not in DISC_SKIP]
        except xiso_extract.IsoError as e:
            raise InstallError(str(e))
    else:
        pkg, hdr = inspect_package(pkg_path)
        if f"{hdr.title_id:08X}" != TITLE_ID:
            raise InstallError(f"This package is for title {hdr.title_id:08X}, not Forza Horizon "
                               f"({TITLE_ID}).")
        if hdr.content_type != GOD:
            raise InstallError("This is not a Games on Demand package (the base game is the file "
                               f"under {TITLE_ID}/00007000). DLC goes under Install DLC.")
        try:
            entries = pkg.entries()
        except SystemExit as e:
            raise InstallError(str(e))
    if not any(e.path.lower() == "default.xex" for e in entries):
        raise InstallError("There is no default.xex here: this is not the base game. For a disc, "
                           "choose Disc 1, the one with default.xex.")
    return pkg_path, pkg, entries


def extract_game(package: str, dest: Path, progress, cancelled=lambda: False, note=lambda text: None):
    """Extract a Games on Demand package to dest (default.xex ends up in dest). progress(done,
    total, name) is called per file. Extracts to a sibling folder first so a failed or
    cancelled run never leaves a half game behind. note(text) gets the verdict on the
    executable (a different printing of the game is accepted and said so)."""
    _pkg_path, pkg, entries = open_game(package)
    total = sum(e.size for e in entries if not e.is_dir)
    part = dest.with_name(dest.name + ".part")
    if free_space(dest.parent) < total + (1 << 28):
        raise InstallError(f"Not enough free disk space: the game needs {total / 2**30:.1f} GB.")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    done = 0
    try:
        # default.xex first: a title update or another game is refused before the long copy
        entries = sorted(entries, key=lambda e: e.path.lower() != "default.xex")
        for n, e in enumerate(entries):
            if cancelled():
                raise Cancelled()
            progress(done, total, e.path)
            xcontent_extract.extract(pkg, e, str(part))
            if n == 0 and e.path.lower() == "default.xex":
                progress(done, total, "checking default.xex (can take a few seconds)")
            done += 0 if e.is_dir else e.size
            if n == 0 and e.path.lower() == "default.xex":
                ok, msg = inspect_xex(part / "default.xex")
                if not ok:
                    raise InstallError(msg)
                note(msg)
        if not (part / "default.xex").is_file():
            raise InstallError("The package has no default.xex: is it the base game?")
        ok, msg = check_facades(part)   # the DLLs of another printing are compared with the supported ones
        if not ok:
            raise InstallError(msg)
    except (Cancelled, InstallError):
        shutil.rmtree(part, ignore_errors=True)
        raise
    except SystemExit as e:
        shutil.rmtree(part, ignore_errors=True)
        raise InstallError(str(e))
    except OSError as e:
        shutil.rmtree(part, ignore_errors=True)
        raise InstallError(f"Disk error: {e}")
    finally:
        for f in getattr(pkg, "files", []):
            with contextlib.suppress(Exception):
                f.close()
    if dest.exists():
        shutil.rmtree(dest)
    os.replace(part, dest)
    progress(total, total, "")
    return total


_DLC_CACHE = {}

_NO_DLC = ("No DLC found in that folder or its subfolders. Pick the folder of your DLC packages, or a Xenia content "
           "folder (or its 0000000000000000, 4D5309C9 or 00000002 folder).")


def _dlc_key(folder: str):
    """The folder plus the names, modification times and sizes of the folders and files the scan
    visits: the same bounded walk from the same start (resolve_root, so in a Xenia content folder the
    00000002 folder that holds the packages), directory listings only; extracted package folders are
    not entered. Times and sizes come from os.stat, not from the listing: on Windows a listing's copy
    of an entry's time (DirEntry.stat) can still be the old one and change later without anything
    being written, so the key read before a scan would not match the one read after it."""
    p = Path(folder).expanduser()
    root = install_dlc.resolve_root(os.path.abspath(str(p)))
    parts = []

    def walk(d, depth):
        try:
            st = os.stat(d)
            entries = sorted(os.scandir(d), key=lambda e: e.name)
            # Directory timestamps may be coarse: names must participate even when adding a file
            # leaves the time equal.
            parts.append((str(d), st.st_mtime_ns, tuple(e.name for e in entries)))
        except OSError:
            return
        for e in entries:
            try:
                if e.is_symlink() or e.name.startswith(".") or e.name.lower() in dlcscan.SYSTEM_NAMES:
                    continue
                if e.is_file():
                    s = os.stat(e.path)
                    parts.append((e.path, s.st_mtime_ns, s.st_size))
                elif e.is_dir() and depth < dlcscan.MAX_DEPTH and not install_dlc.NAME_RE.fullmatch(e.name):
                    walk(e.path, depth + 1)
                elif e.is_dir():
                    parts.append((e.path, os.stat(e.path).st_mtime_ns))
            except OSError:
                continue

    walk(root, 0)
    return (str(p), root, tuple(parts))


def dlc_cached(folder: str):
    """describe_dlc_folder's result if this folder was read already (and did not change), else None.
    Reads directory listings only (see _dlc_key)."""
    got = dlc_snapshot(folder)[1]
    return got[:2] if got else None


def dlc_snapshot(folder: str):
    """Current directory snapshot and its cached result (found, skipped, names of the packages with
    offer 1975), for asynchronous UI probes."""
    key = _dlc_key(folder)
    return key, _DLC_CACHE.get(key)


def dlc_warning(found, fan=()) -> str:
    """Advisory for [(package filename, display name)], using the known package-name table; `fan` names
    the packages that have offer 1975 (the fan-made unicorn cars pack, fan_dlc), named first with what
    it does. This is recognition, not a check of the package's contents or authenticity. No file I/O."""
    fan = {n.upper() for n in fan}
    unknown = [(name, display) for name, display in found
               if not fan_dlc.canonical(name) or name.upper() in fan]
    if not unknown:
        return ""
    unknown.sort(key=lambda item: item[0].upper() not in fan)
    names = "\n".join(f"- {display or name} ({name})" if display and display != name else f"- {name}"
                      for name, display in unknown)
    pack = [fan_dlc.Package(name, display or name, frozenset()) for name, display in unknown if name.upper() in fan]
    return ("Unrecognized DLC packages:\n" + names +
            (f"\n{fan_dlc.fan_text(pack, installed=False)} Leave it out. {fan_dlc.UNICORNS}" if pack else "") +
            "\nThese are not in the launcher's known official package list. You can still install them, "
            "but unofficial or modified packs may cause endless loading. If the game hangs after "
            "installing DLC, try removing these packages first.")


def _fan_names(packages, dirs):
    """Names of the opened STFS packages [(path, display, package)] and extracted package folders
    [(path, name, display, header)] that have offer 1975."""
    out = set()
    for f, _n, pkg in packages:
        try:
            if fan_dlc.is_fan_entries(e.path for e in pkg.entries()):
                out.add(f.name)
        except (SystemExit, Exception):
            pass
    out |= {name for d, name, _disp, _h in dirs if fan_dlc.is_fan_folder(d)}
    return out


def scan_dlc(folder: Path):
    """A DLC folder read recursively: (dirs, files, zips, skipped), see dlcscan.scan_tree."""
    if not folder.is_dir():
        raise InstallError(f"{folder} is not a folder.")
    try:
        root = install_dlc.resolve_root(os.path.abspath(str(folder)))
        return dlcscan.scan_tree(root, install_dlc._child, install_dlc._has_files,
                                 install_dlc.header_display_name, install_dlc.KNOWN_NAMES)
    except OSError as e:
        raise InstallError(f"Cannot read {folder}: {e}")


def _open_dlc_files(files, skipped):
    """[(path, display name, package)] of the marketplace packages among `files`; what is not goes to `skipped`."""
    out = []
    for f in files:
        try:
            pkg = xcontent_extract.open_package(f)
        except (SystemExit, Exception):
            skipped.append((os.path.basename(f), "damaged or unreadable package"))
            continue
        if pkg.hdr.content_type == install_dlc.MARKETPLACE:
            out.append((Path(f), pkg.hdr.display_name, pkg))
        else:
            skipped.append((os.path.basename(f), "a package, but not DLC"))
            _close(pkg)
    return out


def _close(pkg):
    for f in getattr(pkg, "files", []):
        try:
            f.close()
        except Exception:
            pass


def _dedupe(packages, dirs, skipped):
    """Drop a package whose name was seen already (the same pack in two places); the first one is kept."""
    seen, pk, dr = set(), [], []
    for item in packages:
        key = item[0].name.upper()
        if key in seen:
            skipped.append((item[0].name, "duplicate, installed once"))
            _close(item[2])
        else:
            seen.add(key)
            pk.append(item)
    for item in dirs:
        key = item[1].upper()
        if key in seen:
            skipped.append((item[1], "duplicate, installed once"))
        else:
            seen.add(key)
            dr.append(item)
    return pk, dr


def list_dlc(folder: Path):
    """What a DLC folder holds, subfolders included: ([(path, display name, package)] of the STFS
    marketplace packages, [(path, name, display name, header path)] of the extracted package
    folders, [(name, reason)] of what was skipped). Zips are not opened here (describe_dlc_folder
    and install_dlc_folder do)."""
    dirs, files, _zips, skipped = scan_dlc(folder)
    packages, dirs = _dedupe(_open_dlc_files(files, skipped), dirs, skipped)
    return packages, dirs, skipped


def list_dlc_packages(folder: Path):
    """The files of a DLC folder that are STFS marketplace packages: [(path, display name, size)]."""
    return list_dlc(folder)[0]


def describe_dlc_folder(folder: str):
    """([(name, display name)] of the DLC in a folder, [(name, reason)] of what was skipped).
    The DLC is STFS packages (files), extracted package folders (a Xenia content folder or one of
    its subfolders), and packages inside .zip archives, found in subfolders too. Raises
    InstallError. Cached per folder and modification time (each package is opened to read its name)."""
    p = Path(folder).expanduser()
    key = _dlc_key(folder)
    if key not in _DLC_CACHE:
        dirs, files, zips, skipped = scan_dlc(p)
        packages, dirs = _dedupe(_open_dlc_files(files, skipped), dirs, skipped)
        try:
            fan = _fan_names(packages, dirs)
        finally:
            for _f, _n, pkg in packages:
                _close(pkg)
        found = [(f.name, name) for f, name, _ in packages]
        found += [(n, disp) for _p, n, disp, _h in dirs]
        seen = {n.upper() for n, _ in found}
        for z in zips:
            names, zskipped = dlcscan.preview_zip(z)
            skipped += zskipped
            for n in names:
                if n.upper() in seen:
                    skipped.append((n, "duplicate, installed once"))
                else:
                    seen.add(n.upper())
                    found.append((n, f"{n} (in {os.path.basename(z)})"))
        _DLC_CACHE[key] = (found, skipped, fan)
    return _DLC_CACHE[key][:2]


def damaged_note(damaged) -> str:
    """The end of Install DLC's message when packages came out damaged ("" when none did)."""
    if not damaged:
        return ""
    names = list(dict.fromkeys(name for name, _ in damaged))
    return (f" Damaged: {', '.join(names)} ({damaged[0][1]}{'; see the log' if len(damaged) > 1 else ''}). "
            "The game can crash where it uses that content (a damaged Rally pack: Kettle Hills stage 1). "
            "Install it again from an intact copy of the package file.")


def install_dlc_folder(folder: str, user_data: Path, progress, cancelled=lambda: False, log=print,
                       damaged=None):
    """Install every DLC package of a folder, subfolders and zips included (package files and
    extracted package folders). Zip entries are unpacked to a temporary folder under the data
    folder, which is removed afterwards, also on failure or cancel. Returns the number installed.
    A package that installed but is damaged (blocks that fail the package's hashes, or an extracted
    folder whose files differ from the known intact ones, dlccheck) is logged with a WARNING line
    and added to `damaged` as (display name, what is wrong)."""
    stage = None
    opened = []
    try:
        dirs, files, zips, skipped = scan_dlc(Path(folder).expanduser())
        found = _open_dlc_files(files, skipped)
        opened += found
        if zips:
            tmp_root = Path(user_data) / "tmp"
            tmp_root.mkdir(parents=True, exist_ok=True)
            stage = Path(tempfile.mkdtemp(prefix="dlc-", dir=tmp_root))
            try:
                staged, zskipped = dlcscan.stage_zips(zips, stage, cancelled, progress, log)
            except OSError as e:
                raise InstallError(f"Could not unpack the zip into {stage}: {e}")
            skipped += zskipped
            more = _open_dlc_files(staged, skipped)
            opened += more
            found += more
        found, dirs = _dedupe(found, dirs, skipped)
        return _install_found(found, dirs, skipped, user_data, progress, cancelled, log,
                              damaged if damaged is not None else [])
    finally:
        for _f, _n, pkg in opened:
            _close(pkg)
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
            with contextlib.suppress(OSError):
                stage.parent.rmdir()          # only when empty


def _copy_error(e: OSError, shown) -> str:
    """The error of copying a folder, for the log. An OSError's own text has its paths in the extended form and
    with every backslash doubled; `shown` is [(extended path, plain path)] of the folders they are in."""
    def plain(path):
        path = str(path)
        for long, short in shown:
            if path.startswith(long):
                return short + path[len(long):]
        if path.startswith("\\\\?\\UNC\\"):      # reached through a link: a real path in none of those folders
            return "\\\\" + path[8:]
        return path[4:] if path.startswith("\\\\?\\") else path

    if isinstance(e, shutil.Error) and e.args and isinstance(e.args[0], list):   # copytree: one for each file
        files = [f"{plain(src)} to {plain(dst)} ({str(why).split(': ', 1)[0]})" for src, dst, why in e.args[0]]
        more = f" and {len(files) - 3} more" if len(files) > 3 else ""
        return "could not copy " + ", ".join(files[:3]) + more
    names = [plain(n) for n in (e.filename, e.filename2) if n is not None]
    return f"{e.strerror}: {' -> '.join(names)}" if e.strerror and names else str(e)


def _install_found(found, dirs, skipped, user_data, progress, cancelled, log, damaged):
    warning = dlc_warning([(f.name, name) for f, name, _ in found] +
                          [(name, display) for _, name, display, _ in dirs], _fan_names(found, dirs))
    if warning:
        log(warning)
    for n, why in skipped:
        log(f"skipping {n}: {why}")
    if not found and not dirs:
        raise InstallError(_NO_DLC)
    # A pack's files nest up to about 180 characters below the data folder: in a deep one, past Windows'
    # 260-character limit (#1283). The game opens them there from ReIGlue 1810 on; the log shows plain paths.
    plain, user_data = str(user_data), str(paths.long_path(user_data))
    shown = [(user_data, plain)] + [(str(paths.long_path(d)), str(d)) for d, *_ in dirs]
    dirs = [(str(paths.long_path(d)), *rest) for d, *rest in dirs]
    total = 0
    for _f, _n, pkg in found:
        try:
            total += sum(e.size for e in pkg.entries() if not e.is_dir)
        except SystemExit:
            pass
    for d, *_r in dirs:
        total += install_dlc.folder_size(d)
    done = [0]
    real_extract = xcontent_extract.extract

    def counted(pkg, entry, outdir):
        if cancelled():
            raise Cancelled()
        progress(done[0], total, entry.path)
        bad = real_extract(pkg, entry, outdir)
        if not entry.is_dir:
            done[0] += entry.size
        return bad

    digests = {}

    def copy(src, dst):
        if cancelled():
            raise Cancelled()
        progress(done[0], total, os.path.basename(src))
        sha1 = dlccheck.copy_file(src, dst)
        size = os.path.getsize(dst)
        digests[os.path.abspath(src)] = (size, sha1)
        done[0] += size

    xcontent_extract.extract = counted
    count = 0
    try:
        for f, name, _pkg in found:
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    bad = install_dlc.install(str(f), user_data) or []
            except SystemExit as e:
                log(f"{f.name}: {e}")
                continue
            except OSError as e:       # a full disk, no permission: the next package would fail the same way
                raise InstallError(_copy_error(e, shown)) from e
            for line in buf.getvalue().splitlines():
                log(line.replace(user_data, plain))
            for path, blocks in bad:
                damaged.append((name, f"{path} has {blocks} damaged 4 KB block(s)"))
            count += 1
        for d, name, disp, header in dirs:
            digests.clear()
            try:
                install_dlc.install_folder(d, name, header, user_data, copy=copy, display_name=disp)
            except OSError as e:
                log(f"{name}: {_copy_error(e, shown)}")
                continue
            log(f"{disp}: {name}" + ("" if header else " (header generated)"))
            count += 1
            if digests:   # nothing is copied when the folder is the installed one itself
                copied = {os.path.relpath(src, os.path.abspath(d)): v for src, v in digests.items()}
                for problem in dlccheck.compare(name, copied):
                    log(f"WARNING: {name}: {problem}: this extracted copy of {disp} is damaged or "
                        "incomplete, so that content will not work. Install it from an intact package.")
                    damaged.append((disp, problem))
    finally:
        xcontent_extract.extract = real_extract
    if not count:
        raise InstallError("None of the DLC in that folder could be installed (see the log).")
    progress(total, total, "")
    return count


# --- checking default.xex --------------------------------------------------------------------

ENTRY_POINT = 0x82A6FBC0
# The printings of the base game seen so far, by (version, media id). Retail discs and packages come
# in several (same build, other version numbers and media ids); the header says nothing about the
# code, so only the supported printing is accepted on its header alone and any other is accepted
# when its code matches the supported one (xexcheck.py), whether it is listed here or not. The
# labels are for messages.
SUPPORTED = (7, 0x2B7A1346)
KNOWN_BASE = {
    (7, 0x2B7A1346): "Europe/Asia disc, Games on Demand package",
    (9, 0x6368CD69): "retail printing 0.0.0.9",
    (10, 0x2DC7007B): "retail printing 0.0.0.10",
    (12, 0x4000D145): "retail printing 0.0.0.12 (the one Title Update 4 is made for)",
}
REQUIRED_FILES = ("default.xex", "XMediaFacade_default.xex", "SpeechFacade_default.xex")
FLAG_PATCH = 0x60   # delta or full patch (.xexp), not a module


def xex_version(v: int) -> str:
    return f"{v >> 28}.{(v >> 24) & 15}.{(v >> 8) & 0xFFFF}.{v & 0xFF}"


def _what_differs(diffs):
    return "; ".join(diffs[:4]) + (f"; and {len(diffs) - 4} more" if len(diffs) > 4 else "")


def inspect_xex(path: Path):
    """Check a default.xex. Returns (ok, message). Accepted: the base game of Forza Horizon (title
    4D5309C9, entry point 0x82A6FBC0, version equal to its base version) whose code is the supported
    one: the supported printing (0.0.0.7, media 2B7A1346) by its header, any other printing after
    comparing its image with the supported one. Refused, with the reason: another game, a title
    update (TU4 is 0.0.4.12 on base 0.0.0.12, and its code differs; the project applies it itself),
    another executable, a damaged file, or a printing whose code is not the supported one."""
    try:
        with open(path, "rb") as f:
            raw = f.read(0x4000)
    except OSError as e:
        return False, f"Cannot read {path}: {e}"
    if raw[:4] != b"XEX2":
        return False, f"{path.name} is not an Xbox 360 executable (XEX2)."
    info = xexcheck.header_info(raw)
    if info is None:
        return False, f"{path.name} has an unusual header; it is not Forza Horizon's default.xex."
    media, version, base, title, entry, flags = info
    if f"{title:08X}" != TITLE_ID:
        return False, (f"This is not Forza Horizon: its title id is {title:08X}, not {TITLE_ID}. "
                       "Point to the game's Games on Demand package or disc (Disc 1).")
    found = (f"version {xex_version(version)}, base {xex_version(base)}, media id {media:08X}, "
             f"entry point {entry:#x}")
    if flags & FLAG_PATCH:
        return False, (f"This file is a title update patch ({found}), not the game. Choose the game's "
                       "default.xex (the base game from the disc or the plain Games on Demand package); give "
                       "the title update package under Title update.")
    if version != base:
        return False, (f"A title update is already applied to this default.xex ({found}). The launcher applies "
                       "Title Update 4 itself and needs the game without any update: the base game from your "
                       "disc or the plain Games on Demand package, with the update given under Title update.")
    if entry != ENTRY_POINT:
        return False, (f"This default.xex ({found}) is not the executable this project knows (entry point "
                       f"{ENTRY_POINT:#x}). Please report the numbers above (GitHub issues).")
    if (version, media) == SUPPORTED:
        return True, f"Forza Horizon base version ({xex_version(version)}, media id {media:08X})."
    # Another printing: the code decides.
    try:
        same, diffs, intact = xexcheck.check_code(Path(path), "default.xex")
    except (xexcheck.Unreadable, OSError) as e:
        return False, f"Cannot check {path.name}: {e}"
    if not intact:
        return False, (f"This default.xex ({found}) is damaged: its contents do not match its own checksums. "
                       "Extract the game files again.")
    if same:
        return True, (f"This is a different printing of the game (version {xex_version(version)}, media id "
                      f"{media:08X}): its code is the same as the supported one.")
    return False, (f"This default.xex ({found}) is not the supported code: it differs from the supported "
                   f"version ({xex_version(SUPPORTED[0])}) in: {_what_differs(diffs)}. Please report the numbers "
                   "above (GitHub issues, with the launcher.log); a different printing of the game may need support.")


def inspect_facade(path: Path):
    """(ok, message) for XMediaFacade_default.xex / SpeechFacade_default.xex: the supported file by
    its header, another printing's by comparing its image."""
    name = path.name
    try:
        with open(path, "rb") as f:
            raw = f.read(0x4000)
    except OSError as e:
        return False, f"Cannot read {path}: {e}"
    info = xexcheck.header_info(raw)
    if info is None:
        return False, f"{name} is not an Xbox 360 executable (XEX2)."
    media, version, base, _title, _entry, _flags = info
    if (version, base, media) == xex_reference.MODULES[name]["header"]:
        return True, ""
    try:
        same, diffs, intact = xexcheck.check_code(Path(path), name)
    except (xexcheck.Unreadable, OSError) as e:
        return False, f"Cannot check {name}: {e}"
    if not intact:
        return False, f"{name} is damaged: its contents do not match its own checksums. Extract the game files again."
    if not same:
        return False, (f"{name} (version {xex_version(version)}, media id {media:08X}) is not the "
                       f"supported code: it differs in: {_what_differs(diffs)}. Please report this (GitHub issues).")
    return True, ""


def check_facades(folder: Path):
    """(ok, message) for the facade DLLs present in a folder."""
    for n in REQUIRED_FILES[1:]:
        if (folder / n).is_file():
            ok, msg = inspect_facade(folder / n)
            if not ok:
                return False, msg
    return True, ""


def check_game_folder(folder: Path):
    """(ok, message) for an extracted game folder: the three XEX files the build needs and
    a default.xex and facades with the supported code."""
    missing = [n for n in REQUIRED_FILES if not (folder / n).is_file()]
    if missing:
        return False, (f"{folder} is missing {', '.join(missing)}. Choose the folder of the whole extracted "
                       f"game, the one that holds {', '.join(REQUIRED_FILES)} (a default.xex alone is not enough).")
    ok, msg = inspect_xex(folder / "default.xex")
    if not ok:
        return ok, msg
    fok, fmsg = check_facades(folder)
    return (True, msg) if fok else (False, fmsg)


TITLE_UPDATE = 0xB0000


_TU_CACHE = {}


def _tu_key(path: str):
    p = Path(path).expanduser()
    try:
        st = p.stat()
        return (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(p), 0, 0)


def title_update_cached(path: str):
    """The earlier inspect_title_update result for this file as it is now, else None."""
    return _TU_CACHE.get(_tu_key(path))


def inspect_title_update(path: str):
    """(ok, message) for the player's title update package (TU4: the package of the 4000D145
    update, version 4). A zip is unpacked to look inside, so the answer is kept per file, size and
    modification time (the Setup page asks at every refresh, #124)."""
    key = _tu_key(path)
    if key not in _TU_CACHE:
        _TU_CACHE[key] = _inspect_title_update(path)
    return _TU_CACHE[key]


TU_TEMP_PREFIX = "forza-tu-"
# What tempfile.mkdtemp(prefix=TU_TEMP_PREFIX) names a folder: the prefix and 8 random characters.
_TU_TEMP_NAME = re.compile(re.escape(TU_TEMP_PREFIX) + r"[a-z0-9_]{8}")
_tu_temp_swept = False
_tu_temp_lock = __import__("threading").Lock()


def _remove_tu_temp(tmp: str):
    """Removes the folder a zipped title update was unpacked into. A failure is written to the
    launcher log (one entry for the folder, not one per file); a later start removes what is left
    (sweep_tu_temp)."""
    failed = []

    def note(_function, path, exc):
        if not failed:
            failed.append((path, exc if isinstance(exc, BaseException) else exc[1]))
    try:
        if sys.version_info >= (3, 12):
            shutil.rmtree(tmp, onexc=note)
        else:
            shutil.rmtree(tmp, onerror=note)
    except OSError as e:                     # rmtree itself (not one of the entries)
        failed.append((tmp, e))
    if failed:
        path, exc = failed[0]
        paths.log_error(f"Could not remove the title update's temporary folder {tmp} ({path}): {exc}")


def sweep_tu_temp(older_than: float = 3600.0, now: float | None = None, root: str | None = None) -> int:
    """Removes the forza-tu-* folders left in the temporary folder on Windows by every release since
    0.2.4 (#1035: the package was still open when its folder was removed); tools/apply_title_update.py
    uses the same prefix for its own temporary folder, whose leftovers are ours too. Only folders
    directly in the temporary folder, named as tempfile names ours, that hold nothing but regular files
    and folders (no link, junction or other reparse point anywhere; on Linux and macOS, owned by this
    user), with at most 64 entries, and in which nothing changed for `older_than` seconds (another
    launcher may be using a fresh one). On Windows only when the temporary folder is inside the user's
    own profile (_private_temp): elsewhere other users may write there. Each folder is looked at again
    right before anything in it is removed, and the removal stops at any change. Nothing is followed and
    failures are ignored. Returns the number removed."""
    import stat
    import time
    root = root or tempfile.gettempdir()
    if not _private_temp(root):
        return 0
    now = time.time() if now is None else now
    removed = 0
    try:
        with os.scandir(root) as it:
            candidates = [e.path for e in it if _TU_TEMP_NAME.fullmatch(e.name)]
    except OSError:
        return 0
    for top in candidates:
        try:
            files, dirs, newest, seen = [], [], 0.0, {}
            pending = [top]
            while pending:
                d = pending.pop()
                st = os.lstat(d)
                if not _plain(st, stat.S_ISDIR):
                    raise OSError("not a plain folder")
                newest = max(newest, st.st_mtime)
                dirs.append(d)
                seen[d] = (st.st_dev, st.st_ino)
                with os.scandir(d) as it:
                    for e in it:
                        if len(files) + len(dirs) + len(pending) > 64:
                            raise OSError("too many entries for a title update folder")
                        est = os.lstat(e.path)
                        if _plain(est, stat.S_ISDIR):
                            pending.append(e.path)
                        elif _plain(est, stat.S_ISREG):
                            newest = max(newest, est.st_mtime)
                            files.append(e.path)
                        else:
                            raise OSError("a link or special file")
            if now - newest < older_than:
                continue
            for f in files:
                _unchanged(os.path.dirname(f), seen)     # a folder swapped for a link meanwhile: stop
                os.remove(f)
            for d in reversed(dirs):          # the deepest first; a folder that is not empty stays
                _unchanged(d, seen)
                if os.path.dirname(d) in seen:
                    _unchanged(os.path.dirname(d), seen)
                os.rmdir(d)
            removed += 1
        except OSError:
            continue
    return removed


def _unchanged(d, seen):
    """Raises OSError unless the folder `d` is still the plain folder the walk saw (same device and file id)."""
    import stat
    st = os.lstat(d)
    if not _plain(st, stat.S_ISDIR) or (st.st_dev, st.st_ino) != seen[d]:
        raise OSError(f"{d} changed while it was being removed")


def _private_temp(root, windows: bool | None = None, env=None) -> bool:
    """The temporary folder `root` is only the user's own: always outside Windows (there the owner of each
    folder is checked, and mkdtemp makes it private), on Windows when its real path is inside
    %LOCALAPPDATA% or %USERPROFILE% (a TEMP set to a shared folder, such as D:\\Temp, is left alone)."""
    windows = os.name == "nt" if windows is None else windows
    if not windows:
        return True
    env = os.environ if env is None else env
    try:
        real = os.path.normcase(os.path.realpath(root))
        for name in ("LOCALAPPDATA", "USERPROFILE"):
            base = env.get(name)
            if base:
                b = os.path.normcase(os.path.realpath(base)).rstrip("\\/")
                if real == b or real.startswith(b + os.sep):
                    return True
    except (OSError, ValueError):
        pass
    return False


def _plain(st, kind) -> bool:
    """st (from lstat) is of `kind` and is no link, junction or other reparse point, and (outside
    Windows) belongs to this user."""
    if not kind(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:   # FILE_ATTRIBUTE_REPARSE_POINT
        return False
    return not hasattr(os, "getuid") or st.st_uid == os.getuid()


def _sweep_tu_temp_once():
    global _tu_temp_swept
    with _tu_temp_lock:
        if _tu_temp_swept:
            return
        _tu_temp_swept = True
        with contextlib.suppress(Exception):
            sweep_tu_temp()


def _inspect_title_update(path: str):
    import zipfile
    tmp = pkg = None
    try:
        p = Path(path).expanduser()
        if p.is_file() and zipfile.is_zipfile(p):   # a zip holding the package (apply_title_update reads it too)
            _sweep_tu_temp_once()
            with zipfile.ZipFile(p) as z:
                members = [i for i in z.infolist() if not i.is_dir() and i.file_size > 0x1000]
                if len(members) != 1:
                    return False, "This zip does not hold a single title update package."
                tmp = tempfile.mkdtemp(prefix=TU_TEMP_PREFIX)
                p = Path(z.extract(members[0], tmp))
        elif p.is_dir():
            files = [f for f in p.rglob("*") if f.is_file()]
            if len(files) != 1:
                return False, "Choose the title update package file itself."
            p = files[0]
        pkg, hdr = inspect_package(p)
    except (InstallError, OSError, zipfile.BadZipFile) as e:
        return False, str(e)
    finally:
        # Only the header is needed. The package keeps its file open (xcontent_extract), and on
        # Windows an open file cannot be deleted: closed first, or the folder stays (#1035).
        if pkg is not None:
            _close(pkg)
        if tmp:
            _remove_tu_temp(tmp)
    if f"{hdr.title_id:08X}" != TITLE_ID:
        return False, f"This package is for title {hdr.title_id:08X}, not Forza Horizon."
    if hdr.content_type != TITLE_UPDATE:
        return False, (f"This is not a title update (content type {hdr.content_type:#x}); the title update is "
                       "the package under 4D5309C9/000B0000.")
    return True, f"Title update package: {hdr.display_name or p.name}."
