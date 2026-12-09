"""Stable GitHub releases and verified update downloads; never writes the installed app."""
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import GITHUB_URL, __version__, fetch, paths

API_URL = "https://api.github.com/repos/FH1-ReImagined/ForzaHorizon1-ReImagined/releases/latest"
TIMEOUT = 15
# The Windows installer's release asset name (asset_for), the only file name cleanup_downloads removes.
SETUP_NAME = re.compile(r"ForzaHorizon1-ReImagined-Setup-((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))\.exe(\.part)?")


class UpdateError(Exception):
    pass


# A copy that another launcher manages (RecompLauncher, #1012) is updated there: this launcher never checks,
# downloads or installs an update of its own then.
MANAGED_TEXT = ("Updates come from RecompLauncher: update this copy there. This launcher does not check for, download "
                "or install updates itself.")
# What Windows Setup (Inno Setup, installer.iss) always leaves beside the program it installs, and a copy unpacked
# from a zip or tar never has: the uninstaller and its log.
SETUP_UNINSTALLER = ("unins000.exe", "unins000.dat")


def installed_by_setup(folder=None, windows=None) -> bool:
    """This copy was installed by our Windows Setup (its uninstaller is beside the program). Such a copy is never
    managed, whatever the variables or its data folder say: RecompLauncher cannot update it, so it keeps its own
    updates (DESIGN 4, 5.1)."""
    windows = paths.IS_WINDOWS if windows is None else windows
    if not windows or (folder is None and not paths.FROZEN):
        return False
    folder = Path(paths.app_dir() if folder is None else folder)
    return all((folder / name).is_file() for name in SETUP_UNINSTALLER)


def managed(environ=None, root=None, setup=None) -> bool:
    """This copy is managed by RecompLauncher (DESIGN 3.1): started by it (RECOMPLAUNCHER=1 and an absolute
    RECOMPLAUNCHER_DATA), or its data folder of its own recorded that once (record_managed, --prepare): "managed":
    true in P/config/prepare-state.json or P/prepared.json, so a later start from a shortcut or a double click
    counts too. Nothing clears it (docs/launcher.md says the way back). A copy installed by Setup is never managed
    (`setup`: installed_by_setup()); an installer copy that RecompLauncher only starts (RECOMPLAUNCHER=1, no data
    folder) is not either. With no data folder of its own nothing is read."""
    from . import prepare
    if installed_by_setup() if setup is None else setup:
        return False
    if prepare.managed(environ):
        return True
    root = paths.portable_root() if root is None else root
    if root is None:
        return False
    root = Path(root)
    return any(prepare.read_json(f).get("managed") is True for f in (root / prepare.PREPARED, root / prepare.STATE))


def record_managed(environ=None, root=None, source=None, setup=None) -> bool:
    """At a start with both RecompLauncher variables, whose data folder comes from RECOMPLAUNCHER_DATA: "managed":
    true is written once into P/config/prepare-state.json, so the same copy started later from a shortcut is
    managed too, also when --prepare never ran (RecompLauncher's Skip Easy Setup). Never for a copy installed by
    Setup; errors are swallowed. Returns True when it is recorded now or was already."""
    from . import prepare
    if (installed_by_setup() if setup is None else setup) or not prepare.managed(environ):
        return False
    if (paths.portable_source() if source is None else source) != paths.SOURCE_ENV:
        return False
    root = paths.portable_root() if root is None else root
    if root is None:
        return False
    state_path = Path(root) / prepare.STATE
    state = prepare.read_json(state_path)
    if state.get("managed") is True:
        return True
    state["managed"] = True
    try:
        prepare.write_json(state_path, state)
    except OSError:
        return False
    return True


def version_key(value):
    """Only stable three-part release versions. Development builds are not comparable."""
    match = re.fullmatch(r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:\+[0-9A-Za-z.-]+)?", value)
    return tuple(map(int, match.groups())) if match else None


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    digest: str
    size: int


@dataclass(frozen=True)
class Release:
    tag: str
    assets: tuple

    @property
    def url(self):
        return GITHUB_URL + "/releases/tag/" + urllib.parse.quote(self.tag, safe="")

    def newer_than(self, current=__version__):
        key = version_key(current)
        return key is not None and version_key(self.tag) > key

    def asset_for(self, system, flatpak=False, machine="x86_64"):
        if machine.lower() not in ("x86_64", "amd64"):
            return None
        if system == "win32":
            name = f"ForzaHorizon1-ReImagined-Setup-{self.tag.removeprefix('v')}.exe"
        elif system.startswith("linux"):
            name = ("ForzaHorizon1-ReImagined-x86_64.flatpak" if flatpak else
                    "ForzaHorizon1-ReImagined-linux-x86_64.tar.gz")
        else:
            return None
        return next((a for a in self.assets if a.name == name), None)


def parse_release(data):
    if not isinstance(data, dict):
        raise UpdateError("GitHub returned an invalid release. Try checking again later.")
    tag = data.get("tag_name", "")
    if not isinstance(tag, str) or version_key(tag) is None or data.get("draft") or data.get("prerelease"):
        raise UpdateError("The latest release is not a supported stable version. See Releases for details.")
    items = data.get("assets", [])
    if not isinstance(items, list):
        raise UpdateError("GitHub returned an invalid asset list. Try checking again later.")
    assets = []
    prefix = GITHUB_URL + "/releases/download/" + urllib.parse.quote(tag, safe="") + "/"
    for item in items:
        if not isinstance(item, dict):
            continue
        name, url, digest, size = (item.get(k) for k in ("name", "browser_download_url", "digest", "size"))
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.+-]+", name)
                or url != prefix + urllib.parse.quote(name, safe="")
                or not isinstance(digest, str) or not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", digest)
                or type(size) is not int or size <= 0):
            continue  # Never download an unverified asset or one outside this repository/tag.
        assets.append(Asset(name, url, digest[7:].lower(), size))
    return Release(tag, tuple(assets))


def check():
    if managed():
        raise UpdateError(MANAGED_TEXT)
    request = urllib.request.Request(API_URL, headers={
        "User-Agent": "forza-reimagined-launcher/" + __version__,
        "Accept": "application/vnd.github+json",
    })
    try:
        with fetch.urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise UpdateError("GitHub returned too much release data. Try again later.")
        return parse_release(json.loads(raw))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("No published release was found. Try again later.") from exc
        if exc.code in (403, 429):
            raise UpdateError("GitHub's request limit was reached. Try again later or open Releases.") from exc
        raise UpdateError(f"GitHub returned HTTP {exc.code}. Try again later.") from exc
    except fetch.CertificateError as exc:
        raise UpdateError(str(exc)) from exc
    except (OSError, ValueError) as exc:
        raise UpdateError("Could not check for updates. Check your connection and try again.") from exc


def downloads_dir() -> Path:
    """Where the launcher saves release downloads, one folder per tag (Flatpak bundles go to the
    system's Downloads folder instead). Windows: %APPDATA%\\ForzaReImagined\\updates."""
    return paths.config_dir() / "updates"


def cleanup_downloads(directory=None, current=None):
    """Remove Windows Setup files this launcher downloaded for its own version or an older one (#865).

    The launcher saves ForzaHorizon1-ReImagined-Setup-<version>.exe in <directory>/v<version>/ and the
    installer cannot delete itself, so the launcher that starts after it does. A Setup for a newer
    version is kept: that update has not been installed yet (still running, cancelled or failed).
    Only files named exactly as that asset (or its leftover .part), inside the folder of the same tag,
    are touched; anything else, links included, is left alone. A file that cannot be removed yet,
    such as a Setup still open on Windows, is kept for the next start. Returns (removed, kept).
    """
    directory = downloads_dir() if directory is None else Path(directory)
    installed = version_key(__version__ if current is None else current)
    removed, kept = [], []
    if installed is None:   # a development build cannot tell which updates it already has
        return removed, kept
    try:
        folders = [e for e in os.scandir(directory) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return removed, kept
    for folder in folders:
        tag = version_key(folder.name)
        if tag is None or tag > installed:
            continue
        try:
            files = list(os.scandir(folder.path))
        except OSError:
            continue
        for entry in files:
            match = SETUP_NAME.fullmatch(entry.name)
            if not match or version_key(match.group(1)) != tag or not entry.is_file(follow_symlinks=False):
                continue
            path = Path(entry.path)
            try:
                path.unlink()
                removed.append(path)
            except OSError:
                kept.append(path)
        try:
            os.rmdir(folder.path)   # only when nothing else is left in it
        except OSError:
            pass
    return removed, kept


def download(asset: Asset, directory: Path, progress=lambda d, t: None, cancelled=lambda: False):
    """Use a partial file, check size and SHA-256, then atomically expose the completed file."""
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / asset.name
    if cancelled():
        raise fetch.Cancelled()
    if dest.is_file() and dest.stat().st_size == asset.size and fetch.sha256_of(dest) == asset.digest:
        return dest
    part = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(asset.url, headers={"User-Agent": "forza-reimagined-launcher"})
    try:
        digest = hashlib.sha256()
        done = 0
        with fetch.urlopen(request, timeout=TIMEOUT) as response, part.open("wb") as output:
            while True:
                if cancelled():
                    raise fetch.Cancelled()
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                done += len(chunk)
                if done > asset.size:
                    raise UpdateError("The update's size does not match the release. Check again and retry.")
                output.write(chunk)
                digest.update(chunk)
                progress(done, asset.size)
        if cancelled():
            raise fetch.Cancelled()
        if done != asset.size or digest.hexdigest() != asset.digest:
            raise UpdateError("The update failed its integrity check. Check again and download a fresh copy.")
        part.replace(dest)
        return dest
    except OSError as exc:
        raise UpdateError(f"Could not download the update: {exc}. Try again.") from exc
    finally:
        part.unlink(missing_ok=True)
