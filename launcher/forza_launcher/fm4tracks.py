"""Import Forza Motorsport 4's circuits into FH1 from the player's own FM4 Disc 1 (#648).

Experimental. Imported circuits are driven beside Colorado (#1127): every start mounts all of
them, and the title screen's CIRCUITS entry loads one for Free Drive (timed laps) or a Race
with CPU opponents (docs/circuits-menu.md). Colorado stays exactly as it is; with no circuit
imported the game starts exactly as without this.

The import runs the converter (tools/fm4_track_mod.py, then tools/fm4_pvs.py, as
docs/festival_track_spike.md describes; docs/fm4-tracks.md is the players' page) for each
chosen circuit and keeps the result in the data folder:

  <data>/fm4-tracks/<track>/            one imported circuit
      media/tracks/<track>/...          the converted track (bin.zip, ribbons, collision,
                                        fm4_stream_blocks.txt): loose files of the game,
                                        with its road network (<track>.nav, tools/fm4_routes.py)
      media/audio/tracks/<Track>/...    the circuit's ambience sound banks (Colorado's)
      media/zipmanifest.xml             FH1's archive list with the track's bin.zip in it
      stx/<track>_stx_*.bin             FM4's static texture pack numbers (FORZA_FM4_STX)
      spawn.txt                         the start on the grid, from FM4's AI line (FORZA_TRACK_SPAWN)
      lap.txt                           the lap line and sectors for the game's lap timer
      track.json                        what was imported: name, size, start position
      circuit.txt                       its own Tracks rows for the game (tools/circuit_ids.json)
  <data>/fm4-tracks/laps/<track>.jsonl  the laps the game timed there (kept when it is removed),
      <track>.ghost.txt                 and the best lap's trace, time attack's ghost
  <data>/mods/.fm4-track-<track>/       its database (the circuit's rows), game modes and race
                                        route, a mod the Mods page does not list
  <data>/mods/.fm4-circuits-db/         every circuit's rows in one database (over another mod's
                                        database, such as the FM4 cars'), made at the start

Every start with circuits imported passes --fm4_tracks_root=<data>/fm4-tracks: the game mounts
each circuit at game:\\media\\tracks\\<track> (with its sound banks; the zip manifest is made in
the game, forza-recomp/src/hooks/fm4_track_mount.cpp) and its switches follow the world loaded.
The circuits' mods load last. Online play, co-op and Discord are as without circuits. The game
folder is never changed. Nothing is downloaded and nothing leaves this PC.
"""
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from . import cleanenv, mods, paths
from . import fm4cars
from .config import _atomic_write
from .fetch import Cancelled
from .fm4cars import Fm4Error

STORE = "fm4-tracks"
LAP_FILE = "lap.txt"              # the lap line and sectors for the game's lap timer
LAPS = "laps"                     # <data>/fm4-tracks/laps/<track>.jsonl: the game's counted laps
SPAWN_FILE = "spawn.txt"         # x,y,z,fx,fz for the game (fm4_track_mount.cpp)
MARKER = "track.json"
MOD_PREFIX = ".fm4-track-"
MERGED_MOD = ".fm4-circuits-db"   # every circuit's rows in one database (#1127)
OLD_MERGED_MOD = ".fm4-track-db"  # the single circuit's merge before #1127
CIRCUIT_FILE = "circuit.txt"      # the circuit's rows for the game (fm4_track_mod.write_circuit_txt)
FORMAT = 2
FREE_ROAM_TRACK = 317             # TU4's free-roam row: Colorado's, never a circuit's since #1127
COLORADO_317 = ("Colorado", 63, 0)  # TU4's row 317 (MediaName, EnvironmentId, RibbonIndex)
SPAWN_BACK = 15.0                 # metres behind the start line (tools/fm4_spawn.py)

# What players see. Folders not named here are shown split at their capitals.
NAMES = {
    "Alps": "Bernese Alps", "AmalfiGP": "Amalfi Coast", "Catalunya": "Circuit de Catalunya",
    "CrownJewel": "Crown Jewel", "FujimiKaido": "Fujimi Kaido", "Hockenheim": "Hockenheim",
    "Indi": "Indianapolis", "Infin": "Infineon", "LagunaSeca": "Laguna Seca", "LeMans": "Le Mans",
    "MapleValley": "Maple Valley", "Nurburgring": "Nürburgring Nordschleife",
    "NurburgringF1": "Nürburgring GP", "RoadAmerica": "Road America", "RoadAtlanta": "Road Atlanta",
    "SunsetInfield": "Sunset Peninsula", "TopGear": "Top Gear Test Track",
    # FM1-only circuits (tools/fm1_tracks.py OWN_CIRCUITS), staged under names of their own
    "FM1Fujimi": "Fujimi Kaido Hill Climb", "FM1Tokyo": "Tokyo", "FM1NewYork": "New York",
    "FM1PacificShipyards": "Pacific Shipyards", "FM1Rio": "Rio de Janeiro", "FM1AlpineRing": "Alpine Ring",
    "FM1BlueMountains": "Blue Mountains", "FM1RoadAtlanta": "Road Atlanta", "FM1TestTrack": "Test Track",
}
NOT_CIRCUITS = re.compile(r"(?i)^(homespace\d*|ui.*)$")  # FM4's garage sets and menu scenes

EXPERIMENTAL = ("Experimental. Imported circuits are driven beside Colorado: choose CIRCUITS on "
                "the game's title screen, then a circuit and Free Drive or Race. What works: free "
                "driving with timed laps (lap, sectors and best lap on the game's HUD, kept per "
                "circuit), races with 1 to 7 CPU opponents, the circuit's buildings, stands and "
                "collision, the circuit's road on the minimap. You drive your current car. Not "
                "yet: the circuit's own shadows, traffic, the map screen and GPS. Pause > Quit "
                "takes you back to the title and Colorado. Suzuka is the most tested circuit. "
                "Your save is backed up before every start while circuits are imported.")

# Disc 1's files the converter reads besides the circuits' folders.
DISC1_COMMON = ("default.xex", "Media/db", "Media/physics", "Media/AI/Tracks")

# Forza Motorsport (2005, original Xbox) circuits (#930, tools/fm1_tracks.py): FM1's visuals on FM4's
# collision, AI lines and names of the same circuit. Their models take the drawing data (command
# buffers) of FM4 models from these circuits, so Disc 1 must have them.
FM1_TEMPLATES = ("Tsukuba", "Suzuka")
FM1_SUFFIX = " (FM1)"
FM1_KEY = "fm1"                # every FM1 circuit's key begins with it: fm1tsukuba stands beside FM4's tsukuba (#1127)
OLD_FM1 = "imported before FM1 circuits had a place of their own: import it again"
MEGA_IN_IMAGE = "media/cabs/mega.ca2"  # FM1's database archive: the FM1-only circuits' grid and lap


class Fm4TrackError(Fm4Error):
    pass


def display_name(folder: str) -> str:
    return NAMES.get(folder) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", folder)


def key_of(folder: str) -> str:
    """The game's name of a circuit (its track folder): FM4's folder in lower case."""
    return folder.lower()


def fm1_name(folder: str) -> str:
    """The folder name tools/fm1_tracks.py stages FM1's circuit `folder` under (its staged_name): its
    own for an FM1-only one (FM1Tokyo), FM1Tsukuba for FM1's Tsukuba beside FM4's."""
    return folder if folder in _fm1_own() else "FM1" + folder


def old_fm1(info: dict) -> bool:
    """An FM1 circuit imported under FM4's key of it (#933, before #1127): its files and database
    name FM4's circuit, so it cannot stand beside it and has to be imported again."""
    return info.get("source") == "FM1" and not str(info.get("key", "")).startswith(FM1_KEY)


def store(cfg) -> Path:
    return Path(cfg.data_home()) / STORE


def mod_folder(key: str) -> str:
    return MOD_PREFIX + key


def _gb(n):
    return f"{n / (1 << 30):.1f} GB" if n >= 1 << 30 else f"{n / (1 << 20):.0f} MB"


def size_text(n: int) -> str:
    return _gb(n)


def _tree_size(p: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return total


# ---- What is installed --------------------------------------------------------------------------

WORLD_KINDS = ("fh2ff", "fh2")    # track.json's kind of a Forza Horizon 2 world (fh2ffworld.py)


def is_world(info: dict) -> bool:
    """Whether an import is one of Forza Horizon 2's worlds (#821), not a circuit: its database
    has free roam's row 317 on the world, and nothing of a circuit is done to it."""
    return info.get("kind") in WORLD_KINDS


def installed(cfg) -> list:
    """The imported circuits, by name: each its track.json (key, folder, name, size, spawn...)."""
    return [i for i in imports(cfg) if not is_world(i)]


def imports(cfg) -> list:
    """Everything in the store: the circuits and Forza Horizon 2's worlds (fh2ffworld.py)."""
    out = []
    try:
        dirs = sorted(store(cfg).iterdir())
    except OSError:
        return out
    for d in dirs:
        if d.name.startswith(".") or not d.is_dir():
            continue
        try:
            info = json.loads((d / MARKER).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(info, dict) or info.get("key") != d.name:
            continue
        info["path"] = str(d)
        out.append(info)
    return sorted(out, key=lambda i: i.get("name", i["key"]).lower())


def find(cfg, key: str):
    return next((i for i in imports(cfg) if i["key"] == key), None)


def total_size(cfg) -> int:
    return sum(int(i.get("size", 0)) for i in installed(cfg))


def remove(cfg, key: str):
    """Deletes an imported circuit (its folder and its database mod)."""
    if not re.fullmatch(r"[a-z0-9_]+", key or ""):
        raise Fm4TrackError(f"{key!r} is not an imported circuit.")
    d = store(cfg) / key
    m = mods.mods_dir(cfg) / mod_folder(key)
    if d.exists() and not (d / MARKER).is_file():
        raise Fm4TrackError(f"{d} was not made by Import FM4 tracks: it is left alone.")
    for p in (m, d):
        if p.exists() and not fm4cars._remove(p):
            raise Fm4TrackError(f"{p} could not be deleted: a program has a file of it open.")


# ---- The disc -----------------------------------------------------------------------------------

def _circuit_folders(names) -> list:
    """FM4's circuits among a disc's paths (lower case or as stored): the folders of
    media/tracks that hold a bin.zip and a Ribbon_NN layout, as stored."""
    found, ribbons = {}, set()
    for n in names:
        parts = n.replace("\\", "/").split("/")
        if len(parts) >= 4 and parts[0].lower() == "media" and parts[1].lower() == "tracks":
            folder = parts[2]
            if NOT_CIRCUITS.match(folder):
                continue
            if len(parts) == 4 and parts[3].lower() == "bin.zip":
                found[folder.lower()] = folder
            if re.fullmatch(r"(?i)ribbon_\d\d", parts[3]):
                ribbons.add(folder.lower())
    return sorted((found[k] for k in found if k in ribbons), key=str.lower)


class Disc:
    """FM4's Disc 1 as chosen: a folder with its files, or a disc image or Games on Demand
    package whose files are read as needed (into work). circuits: FM4's track folders."""

    def __init__(self, root: Path | None, volume_kind=None, volume_path=None, circuits=(), sizes=None,
                 work: Path | None = None):
        self.root, self.kind, self.path = root, volume_kind, volume_path
        self.circuits, self.sizes, self.work = list(circuits), dict(sizes or {}), work

    def size_of(self, folder) -> int:
        return self.sizes.get(folder.lower(), 0)

    def folder(self, names, progress, cancelled) -> Path:
        """The disc's folder holding DISC1_COMMON and the circuits `names` (read from the image
        into work when it is one)."""
        if self.root is not None and self.kind is None:
            return self.root
        out = self.work / "disc1"
        volume = fm4cars._open_volume(self.kind, self.path)
        try:
            have = {e.path.replace("\\", "/").lower() for e in volume.entries()}
            wanted = [p for p in DISC1_COMMON if p.lower() in have or
                      any(h.startswith(p.lower() + "/") for h in have)]
            todo = [f"Media/tracks/{n}" for n in names if not (out / "Media" / "tracks" / n).is_dir()]
            fm4cars._extract(volume, out, wanted + todo, "Reading Disc 1: ", progress, cancelled)
        finally:
            fm4cars._close(volume)
        return out


def open_disc(disc1, work: Path, progress=lambda n, t, s: None, cancelled=lambda: False) -> Disc:
    """Reads what Disc 1 holds (an image is not unpacked yet: its circuits are listed from its
    file table). Raises Fm4Error in plain words when the choice is not FM4's Disc 1."""
    paths.ensure_tools_importable()
    found = fm4cars._choice(disc1, 1, work, {}, progress, cancelled)
    errors = []
    for kind, path in found.discs:
        try:
            if kind == "folder":
                fm4cars._check_disc1(path)
                tracks = fm4cars._find_ci(path, "Media", "tracks")
                listed, sizes = [], {}
                if tracks:
                    for d in sorted(tracks.iterdir()):
                        if d.is_dir():
                            for f in d.iterdir():
                                listed.append(f"media/tracks/{d.name}/{f.name}")
                for c in _circuit_folders(listed):
                    sizes[c.lower()] = _tree_size(tracks / c)
                return Disc(path, circuits=_circuit_folders(listed), sizes=sizes, work=work)
            volume = fm4cars._open_volume(kind, path)
            try:
                entries = volume.entries()
                names = {e.path.replace("\\", "/") for e in entries}
                low = {n.lower() for n in names}
                if "default.xex" not in low:
                    if any(x.startswith("content/") for x in low):
                        raise Fm4Error(fm4cars.DISC2_AS_DISC1)
                    raise Fm4Error(f"{path.name} is not Forza Motorsport 4's Disc 1: it has no default.xex. "
                                   + fm4cars.CHOOSE[1])
                xex_dir = work / "disc1"
                fm4cars._extract(volume, xex_dir, ("default.xex",), "Reading Disc 1: ", progress, cancelled)
                fm4cars._check_xex(xex_dir / "default.xex")
                if "media/db/gamedb.slt" not in low:
                    raise Fm4Error(f"{path.name} is not Forza Motorsport 4's Disc 1: it has no Media/db/gamedb.slt.")
                circuits = _circuit_folders(names)
                sizes = {}
                for e in entries:
                    parts = e.path.replace("\\", "/").split("/")
                    if not e.is_dir and len(parts) >= 4 and parts[0].lower() == "media" and parts[1].lower() == "tracks":
                        sizes[parts[2].lower()] = sizes.get(parts[2].lower(), 0) + e.size
            finally:
                fm4cars._close(volume)
            return Disc(None, kind, path, circuits, sizes, work)
        except Fm4Error as e:
            errors.append(str(e))
    if errors:
        raise Fm4Error(fm4cars.DISC2_AS_DISC1 if fm4cars.DISC2_AS_DISC1 in errors else errors[0])
    if found.packs or found.unpacked:
        raise Fm4Error(f"{found.label} holds Forza Motorsport 4's Disc 2 car packs, not Disc 1. The "
                       "circuits are on Disc 1 (the play disc).")
    raise Fm4Error(fm4cars._nothing(found, 1))


# ---- Converting ---------------------------------------------------------------------------------

def tool_command(script: str, *args) -> list:
    """The command that runs a converter tool: this launcher runs it when frozen (--run-script)."""
    d = paths.tools_dir()
    if d is None or not (d / script).is_file():
        raise Fm4TrackError(f"The converter ({script}) is missing from this launcher.")
    return [sys.executable] + (["--run-script"] if paths.FROZEN else []) + [str(d / script)] + [str(a) for a in args]


def _tool_env(extra=None):
    env = cleanenv.clean_environment()
    # the converter's test switches stay out of a player's import: its defaults are the tested ones
    for k in list(env):
        if k.startswith(("FM4_", "FORZA_")):
            del env[k]
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env.update(extra or {})
    return env


def run_tool(cmd, env, on_line, cancelled, cwd=None):
    """Runs a converter step; each line it prints goes to on_line. A cancel stops the process.
    Raises Fm4TrackError with its last lines when it fails."""
    kw = {}
    if paths.IS_WINDOWS:
        kw["creationflags"] = 0x08000000  # no console window
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                env=env, cwd=cwd, text=True, encoding="utf-8", errors="replace", **kw)
    except OSError as e:
        raise Fm4TrackError(f"The converter could not start: {e}") from None
    tail = []

    def read():
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                tail.append(line)
                del tail[:-20]
                on_line(line)
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    while proc.poll() is None:
        if cancelled():
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            reader.join(5)
            raise Cancelled()
        time.sleep(0.2)
    reader.join(5)
    if proc.returncode != 0:
        last = "\n".join(tail[-6:]) or f"exit code {proc.returncode}"
        raise Fm4TrackError(f"The converter stopped with an error:\n{last}")


def spawn_of(disc_root: Path, folder: str, ribbon: int):
    """The grid spawn x,y,z,fx,fz from FM4's AI line of the ribbon free roam loads, or None."""
    paths.ensure_tools_importable()
    import fm4_spawn
    ai = fm4cars._find_ci(disc_root, "Media", "AI", "Tracks")
    if not ai:
        return None
    geos = {p.name.lower(): p for p in ai.iterdir() if p.suffix.lower() == ".geo"}
    want = f"{folder.lower()}_{ribbon:02d}.geo"
    geo = geos.get(want) or next((geos[n] for n in sorted(geos)
                                  if re.fullmatch(re.escape(folder.lower()) + r"_\d\d\.geo", n)), None)
    if geo is None:
        return None
    try:
        pts = fm4_spawn.waypoints(str(geo))
        x, y, z, fx, fz = fm4_spawn.place(pts, 0, SPAWN_BACK)
    except (SystemExit, OSError, KeyError, ValueError, IndexError):
        return None
    return f"{x:.1f},{y:.1f},{z:.1f},{fx:.3f},{fz:.3f}"


def _ensure_festival_node(track_dir: Path, spawn):
    """FH1's free-roam startup dereferences this Colorado node on imported circuits too."""
    # The converter maps the free-roam layout to Ribbon_00, even when it started as Ribbon_01.
    ribbon = fm4cars._find_ci(track_dir, "Ribbon_00") or track_dir / "Ribbon_00"
    path = fm4cars._find_ci(ribbon, "gameobjs.xml") or ribbon / "gameobjs.xml"
    try:
        root = ET.parse(path, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))).getroot()
    except FileNotFoundError:
        root = ET.Element("GameObjs")
    except ET.ParseError as exc:
        raise Fm4TrackError("Could not read the circuit's GameObjs.xml. Import the circuit again.") from exc
    if root.tag != "GameObjs":
        raise Fm4TrackError("Could not read the circuit's GameObjs.xml. Import the circuit again.")
    node_id = "FESTIVAL_SECOND_NODE"
    if any(obj.get("GameplayID") == node_id for obj in root):
        return
    try:
        x, y, z, fx, fz = map(float, (spawn or "").split(","))
        if not all(map(math.isfinite, (x, y, z, fx, fz))):
            raise ValueError
    except ValueError as exc:
        raise Fm4TrackError("The circuit has no valid grid position. Import it again from FM4 Disc 1.") from exc
    length = math.hypot(fx, fz)
    fx, fz = (fx / length, fz / length) if length else (0, 1)
    last = max((int(obj.tag[3:]) for obj in root
                if isinstance(obj.tag, str) and re.fullmatch(r"Obj[0-9]+", obj.tag)), default=-1)
    node = ET.SubElement(root, f"Obj{last + 1}", GameplayID=node_id)
    ET.SubElement(node, "Pos", x=str(x), y=str(y), z=str(z))
    orientation = ET.SubElement(node, "Orientation")
    for axis, vector in (("XAxis", (fz, 0, -fx)), ("YAxis", (0, 1, 0)), ("ZAxis", (fx, 0, fz))):
        ET.SubElement(orientation, axis, dict(zip("xyz", (f"{v:.6f}" for v in vector))))
    _atomic_write(path, ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n")


def lap_line(disc_root: Path, folder: str, ribbon: int, name: str):
    """lap.txt for the game's lap timer (tools/fm4_timing.py: FM4's AI line, its sectors and
    length), or None when the disc has no AI line for the circuit."""
    paths.ensure_tools_importable()
    import fm4_timing
    try:
        return fm4_timing.build(str(disc_root), folder, ribbon, name)
    except (SystemExit, OSError, ValueError, KeyError, IndexError, sqlite3.Error):
        return None


def laps(cfg, key: str) -> list:
    """The counted laps on circuit `key`, oldest first: the game adds one JSON object a line to
    <data>/fm4-tracks/laps/<track>.jsonl (time and sectors in seconds, date, lap, best)."""
    out = []
    try:
        text = (store(cfg) / LAPS / f"{key}.jsonl").read_text(encoding="utf-8")
    except OSError:
        return out
    for row in text.splitlines():
        try:
            lap = json.loads(row)
        except ValueError:
            continue
        if isinstance(lap, dict) and isinstance(lap.get("time"), (int, float)) and lap["time"] > 0:
            out.append(lap)
    return out


def lap_circuits(cfg) -> list:
    """[(key, name)] of the imported circuits and of those with laps (removed since), by name."""
    names = {i["key"]: i.get("name", i["key"]) for i in installed(cfg)}
    try:
        for p in (store(cfg) / LAPS).glob("*.jsonl"):
            lower = {k.lower(): v for k, v in NAMES.items()}
            fm1 = p.stem.startswith(FM1_KEY)
            bare = p.stem[len(FM1_KEY):] if fm1 else p.stem
            names.setdefault(p.stem, (lower.get(p.stem) or lower.get(bare, bare.capitalize()))
                             + (FM1_SUFFIX if fm1 else ""))
    except OSError:
        pass
    return sorted(names.items(), key=lambda kv: kv[1].lower())


def best_lap(cfg, key: str):
    times = [lap["time"] for lap in laps(cfg, key)]
    return min(times) if times else None


def lap_text(seconds) -> str:
    if seconds is None:
        return ""
    cs = round(seconds * 100)
    return f"{cs // 6000}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def free_roam_ribbon(track_dir: Path) -> int:
    """The layout free roam loads: Ribbon_00, else the first (fm4_track_mod.ribbon_as_zero)."""
    nums = sorted(int(d.name[7:]) for d in track_dir.iterdir()
                  if d.is_dir() and re.fullmatch(r"(?i)ribbon_\d\d", d.name))
    return 0 if not nums or 0 in nums else nums[0]


def _need_space(where: Path, need: int):
    try:
        free = shutil.disk_usage(where).free
    except OSError:
        return
    if need + (512 << 20) > free:
        raise Fm4TrackError(f"Importing these circuits needs about {_gb(need)} of free space on the drive "
                            f"of the data folder, and it has {_gb(free)}. Choose fewer circuits or free "
                            "some space.")


def estimate(disc: Disc, names) -> tuple:
    """(bytes the imported circuits take, bytes needed while importing) for `names`: about 3x
    a circuit's folder on the disc once converted, 7x the largest while one converts."""
    sizes = [disc.size_of(n) or (100 << 20) for n in names]
    kept = sum(int(s * 3.2) for s in sizes)
    return kept, kept + (max(sizes) * 7 if sizes else 0)


def all_layouts(cfg) -> bool:
    """Import every lap layout of a circuit to race (#1127), not only its main one: the import
    page's choice, kept in the config. The layouts' track files are imported either way (each
    FM4 ribbon folder); each other layout adds a race route and a database row, a few hundred KB."""
    s = cfg.d.get("fm4_tracks")
    return bool(isinstance(s, dict) and s.get("all_layouts"))


def set_all_layouts(cfg, on: bool):
    s = cfg.d.get("fm4_tracks")
    if not isinstance(s, dict):
        s = cfg.d["fm4_tracks"] = {"selected": ""}
    s["all_layouts"] = bool(on)
    cfg.save()


def _fm1_image_tracks(image) -> dict:
    """{FM1 folder name, lower case: its path in the image} of the circuits an FM1 disc image
    (the original Xbox's XGD1, or a plain XDVDFS image: tools/xiso_extract.py) holds."""
    import xiso_extract
    try:
        iso = xiso_extract.open_iso(image)
    except (OSError, xiso_extract.IsoError) as e:
        raise Fm4TrackError(f"{Path(image).name} could not be read as a disc image: {e}") from None
    try:
        out = {}
        for e in iso.entries():
            parts = e.path.replace("\\", "/").split("/")
            if (len(parts) == 4 and parts[0].lower() == "media" and parts[1].lower() == "tracks"
                    and parts[3].lower() == "quickpreview1.xb2"):
                out[parts[2].lower()] = "/".join(parts[:3])
            if (len(parts) == 4 and parts[0].lower() == "media" and parts[1].lower() == "tracks"
                    and parts[3].lower() == "quickpreview1.col"):  # FM1-only circuits' collision
                out["/".join(parts).lower()] = "/".join(parts)
            if "/".join(parts).lower() == MEGA_IN_IMAGE:  # the FM1-only circuits' grid and lap
                out[MEGA_IN_IMAGE] = "/".join(parts)
        return out
    except xiso_extract.IsoError as e:
        raise Fm4TrackError(f"{Path(image).name}: {e}") from None
    finally:
        iso.close()


def fm1_folder(fm1_choice, names, work: Path, progress=lambda d, t, n: None, cancelled=lambda: False) -> Path:
    """The FM1 disc's folder for the circuits `names` (FM4 folder names): the chosen folder, or
    those circuits' folders read from the chosen disc image into work/fm1."""
    choice = Path(fm1_choice)
    if not choice.is_file():
        return choice
    paths.ensure_tools_importable()
    import fm1_tracks
    import xiso_extract
    have = _fm1_image_tracks(choice)
    folders = {n: (fm1_tracks.CIRCUITS.get(n) or fm1_tracks.OWN_CIRCUITS.get(n) or ("",))[0].lower() for n in names}
    wanted = [have[f] for f in folders.values() if f in have]
    if any(n in fm1_tracks.OWN_CIRCUITS for n in names):  # their grid, cameras and lap: the database archive
        wanted.append("media/cabs/Mega.ca2")
    out = work / "fm1"
    iso = xiso_extract.open_iso(choice)
    try:
        fm4cars._extract(iso, out, wanted, "Reading FM1's disc: ", progress, cancelled)
    finally:
        iso.close()
    return out


def _fm1_own() -> dict:
    """tools/fm1_tracks.py OWN_CIRCUITS: FM1 circuits FM4 has no collision of, made from FM1's own"""
    paths.ensure_tools_importable()
    import fm1_tracks
    return fm1_tracks.OWN_CIRCUITS


def fm1_circuits(fm1_dir) -> list:
    """The circuits of Forza Motorsport's (2005, original Xbox) disc that can be imported, by FM4
    folder name (tools/fm1_tracks.py CIRCUITS): fm1_dir is the disc's folder or its disc image.
    Raises Fm4TrackError in plain words when it is not that disc."""
    paths.ensure_tools_importable()
    import fm1_tracks
    if Path(fm1_dir).is_file():
        have = _fm1_image_tracks(fm1_dir)
        if not have:
            raise Fm4TrackError(f"{Path(fm1_dir).name} is not Forza Motorsport's disc image: it has no "
                                "circuits under media/Tracks.")
        found = [c for c, (f1, _) in fm1_tracks.CIRCUITS.items() if f1.lower() in have]
        if MEGA_IN_IMAGE in have:
            found += [c for c, own in fm1_tracks.OWN_CIRCUITS.items()
                      if own[0].lower() in have and f"media/tracks/{own[0].lower()}/quickpreview1.col" in have]
        if not found:
            raise Fm4TrackError(f"{Path(fm1_dir).name} has none of the circuits the import knows "
                                f"({', '.join(display_name(c) for c in fm1_tracks.CIRCUITS)}).")
        return found
    tracks = fm1_tracks.fm1_tracks_dir(str(fm1_dir))
    if not tracks:
        raise Fm4TrackError(f"{Path(fm1_dir).name} is not Forza Motorsport's disc: it has no media/Tracks folder. "
                            "Choose the original Xbox game's disc image, or the folder with its disc's files.")
    found = [c for c, (f1, _) in fm1_tracks.CIRCUITS.items() if fm1_tracks.find_ci(tracks, f1, "QuickPreview1.xb2")]
    if fm1_tracks.find_ci(str(fm1_dir), "media", "cabs", "Mega.ca2"):  # FM1-only circuits: their grid and lap
        found += [c for c, own in fm1_tracks.OWN_CIRCUITS.items()
                  if fm1_tracks.find_ci(tracks, own[0], "QuickPreview1.xb2")
                  and fm1_tracks.find_ci(tracks, own[0], "QuickPreview1.col")]
    if not found:
        raise Fm4TrackError(f"{Path(fm1_dir).name} has none of the circuits the import knows "
                            f"({', '.join(display_name(c) for c in fm1_tracks.CIRCUITS)}).")
    return found


def build(cfg, disc: Disc, names, progress=lambda f, text: None, cancelled=lambda: False, runner=run_tool,
          fm1_dir=None):
    """Converts and installs the circuits `names` (FM4 folder names) of `disc`. A circuit imported
    before is replaced once its new conversion is complete. Returns a message for the player.
    fm1_dir: Forza Motorsport's (2005) disc folder or disc image: the circuits are FM1's (#930), laid out as FM4
    ones by tools/fm1_tracks.py with FM4's collision and AI lines, under keys of their own (fm1_name):
    an FM4 import of the same circuit stays beside them.
    With all_layouts(cfg), every lap layout of an FM4 circuit can be raced (CIRCUITS > LAYOUT)."""
    if not names:
        raise Fm4TrackError("Choose at least one circuit.")
    if fm1_dir is not None:
        missing = [t for t in FM1_TEMPLATES if t not in disc.circuits]
        if missing:
            raise Fm4TrackError(f"FM1 circuits take FM4 models' drawing data from {' and '.join(missing)}, "
                                "which this Disc 1 does not have.")
    game = Path(cfg.game_files())
    if not (game / "default.xex").is_file() or not (game / "media" / "zipmanifest.xml").is_file():
        raise Fm4TrackError("FH1's game files are not set up yet: open Setup first.")
    update = fm4cars._update_root(cfg)
    if update is None:
        raise Fm4TrackError("FH1's Title Update 4 (its media.zip) was not found: FM4 circuits need the "
                            "Title Update 4 build. Set it up in Setup.")
    root = store(cfg)
    root.mkdir(parents=True, exist_ok=True)
    _, need = estimate(disc, names)
    _need_space(root, need)
    for old in root.glob(".work-*"):  # an earlier import's, its cleanup refused
        if old.is_dir() and not old.is_symlink():
            fm4cars._remove(old)
    work = Path(tempfile.mkdtemp(prefix=".work-", dir=root))
    per = 4 if fm1_dir is not None else 3
    steps = len(names) * per + 1
    done = [0]

    def step(text, inner=0.0):
        progress(min(1.0, (done[0] + inner) / steps), text)

    imported, failed = [], []
    try:
        own = set(_fm1_own()) if fm1_dir is not None else set()
        wanted = ([n for n in names if n not in own]  # FM1-only circuits have no FM4 folder
                  + ([t for t in FM1_TEMPLATES if t not in names] if fm1_dir is not None else []))
        src = disc.folder(wanted, lambda d, t, n: step(n, d / t if t else 0), cancelled)
        if fm1_dir is not None:  # a disc image: the chosen circuits' folders are read from it
            fm1_dir = fm1_folder(fm1_dir, names, work, lambda d, t, n: step(n, d / t if t else 0), cancelled)
        done[0] = 1
        for folder in names:
            if cancelled():
                raise Cancelled()
            name = display_name(folder) + (FM1_SUFFIX if fm1_dir is not None else "")

            def circuit_step(k, text, name=name):  # k: converter steps finished with this line
                done[0] += k
                step(f"{name}: {text}")
            staged = work / (key_of(folder) + "-fm1")
            try:
                circuit_src, source, as_folder = src, "FM4", folder
                if fm1_dir is not None:
                    # FM1's visuals in an FM4-disc-shaped folder, with FM4's files for the circuit
                    circuit_step(0, "laying out FM1's circuit")
                    runner(tool_command("fm1_tracks.py", "stage", fm1_dir, src, folder, staged),
                           _tool_env(), lambda line: circuit_step(0, line[:120]), cancelled)
                    circuit_step(1, "laid out")
                    circuit_src, source, as_folder = staged, "FM1", fm1_name(folder)
                _build_one(cfg, circuit_src, as_folder, game, Path(update), work / key_of(folder), name,
                           circuit_step, cancelled, runner, source)
                old = find(cfg, key_of(folder)) if source == "FM1" else None
                if old and old_fm1(old):  # its import from before #1127, under FM4's key
                    remove(cfg, old["key"])
                imported.append(name)
            except Fm4TrackError as e:
                failed.append(f"{name}: {e}")
            except Cancelled:
                raise
            finally:
                shutil.rmtree(work / key_of(folder), ignore_errors=True)
                shutil.rmtree(staged, ignore_errors=True)
            done[0] = 1 + per * (names.index(folder) + 1)
    finally:
        fm4cars._remove(work)  # when a program still holds a file of it, the next import deletes it
    if not imported:
        raise Fm4TrackError("No circuit could be imported. " + " ".join(failed[:3]))
    game_name = "Forza Motorsport (2005)" if fm1_dir is not None else "Forza Motorsport 4"
    msg = (f"Imported {len(imported)} {game_name} circuit(s): {', '.join(imported)}. Choose "
           "CIRCUITS on the game's title screen to drive them (experimental).")
    if failed:
        msg += f" {len(failed)} could not be converted: " + "; ".join(failed[:3])
    return msg


def _build_one(cfg, disc_root: Path, folder, game: Path, update: Path, work: Path, name, step, cancelled, runner,
               source="FM4"):
    key = key_of(folder)
    track_src = fm4cars._find_ci(disc_root, "Media", "tracks", folder)
    db = fm4cars._find_ci(disc_root, "Media", "db", "gamedb.slt")
    if not track_src or not (track_src / "bin.zip").is_file():
        raise Fm4TrackError(f"Disc 1 has no Media/tracks/{folder}/bin.zip.")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    mod, loose, out = work / "mod", work / "loose", work / "out"
    env = _tool_env({"FM4_DISC": str(disc_root)})
    say = lambda line: step(0, line[:120])
    step(0, "reading the circuit")
    # FM4's AI lines: the circuit's road network and race route (tools/fm4_routes.py)
    ai = fm4cars._find_ci(disc_root, "Media", "AI", "Tracks")
    runner(tool_command("fm4_track_mod.py", track_src, update / "media.zip", mod, "--fm4-db", db or "",
                        "--circuit", "--fh1-disc", game, "--loose", loose,
                        *(("--fm4-ai", ai) if ai else ()), *(("--all-layouts",) if all_layouts(cfg) and source == "FM4" else ())),
           env, say, cancelled)
    step(1, "converting the layout, zones and collision")
    # FM1's circuits: zones of their own and their six neighbours' instances, without the next ring's
    # (#940's FM4_PVS_FAR_NEAR). FM1's meshes are models of their own, so a zone and its six then
    # ask for more models and textures than UpdatePVS's load list of 6,144 holds: Tokyo's 3,023 and
    # 1,268 faulted in CachedLoadBatcher::AddRequest as it loaded; its 2,594 and 1,100 drive (#933).
    pvs_env = dict(env, FM4_PVS_FAR_NEAR="0") if source == "FM1" else env
    runner(tool_command("fm4_pvs.py", "convert", mod, game, out), pvs_env, say, cancelled)
    step(1, "installing")
    staged = work / "staged"
    # the track: the converted loose files, then the mod's own track folder over them
    # (reconvert_track.sh: cp -r mod/media/tracks/<t>/. loose/media/tracks/<t>/)
    t_out = out / "media" / "tracks" / key
    t_mod = mod / "media" / "tracks" / key
    if not (t_out / "bin.zip").is_file() or not t_mod.is_dir():
        raise Fm4TrackError("The converter wrote no track archive (bin.zip).")
    dest = staged / "media" / "tracks" / key
    shutil.copytree(t_out, dest)
    shutil.copytree(t_mod, dest, dirs_exist_ok=True)
    manifest = out / "media" / "zipmanifest.xml"
    if not manifest.is_file():
        raise Fm4TrackError("The converter wrote no zipmanifest.xml.")
    shutil.copyfile(manifest, staged / "media" / "zipmanifest.xml")
    audio = loose / "media" / "audio" / "tracks"
    if audio.is_dir():
        shutil.copytree(audio, staged / "media" / "audio" / "tracks")
    (staged / "stx").mkdir()
    for f in out.glob(f"{key}_stx_*.bin"):
        shutil.copyfile(f, staged / "stx" / f.name)
    if not (staged / "stx" / f"{key}_stx_numbers.bin").is_file():
        raise Fm4TrackError("The converter wrote no static texture numbers.")
    # the database, game modes and race route: a mod of their own (the cars' kind of files; the
    # game reads a route from its aiopenworld archive, which a mod's files are laid over). The
    # map profiles the converter also writes (FH1's own with every road in its driven colour)
    # stay out: the mod loads with Colorado too (#1127)
    db_mod = work / "dbmod"
    for part in ("db", "gamemodes", "aiopenworld"):
        if (mod / "media" / part).is_dir():
            shutil.copytree(mod / "media" / part, db_mod / "media" / part)
    if not (db_mod / "media" / "db" / "gamedb.slt").is_file():
        raise Fm4TrackError("The converter wrote no database.")
    (db_mod / "mod.toml").write_text(f'name = "FM4 circuit: {name}"\n'
                                     'description = "Made by Import FM4 tracks from your own FM4 disc. Never share it."\n',
                                     encoding="utf-8")
    ribbon = free_roam_ribbon(track_src)
    spawn = spawn_of(disc_root, folder, ribbon)
    _ensure_festival_node(dest, spawn)
    info = {"format": FORMAT, "key": key, "folder": folder, "name": name, "source": source, "ribbon": ribbon,
            "spawn": spawn, "imported": time.strftime("%Y-%m-%d %H:%M"),
            "size": _tree_size(staged) + _tree_size(db_mod)}
    (staged / MARKER).write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    if info["spawn"]:
        (staged / SPAWN_FILE).write_text(info["spawn"] + "\n", encoding="utf-8")
    lap = lap_line(disc_root, folder, ribbon, name)
    if lap:
        (staged / LAP_FILE).write_text(lap, encoding="utf-8")
    if not (mod / CIRCUIT_FILE).is_file():
        raise Fm4TrackError("The converter wrote no circuit.txt (the circuit's rows).")
    _write_circuit_file(staged / CIRCUIT_FILE, (mod / CIRCUIT_FILE).read_text(encoding="utf-8"), name)
    if cancelled():
        raise Cancelled()
    _publish(cfg, key, staged, db_mod)


def _publish(cfg, key, staged: Path, db_mod: Path):
    """Moves the staged circuit and its mod in place of an earlier import of it."""
    target = store(cfg) / key
    mtarget = mods.mods_dir(cfg) / mod_folder(key)
    mtarget.parent.mkdir(parents=True, exist_ok=True)
    for t in (target, mtarget):
        if t.is_symlink():
            raise Fm4TrackError(f"{t} is a link, not made by Import FM4 tracks. Move it first.")
    if target.exists() and not (target / MARKER).is_file():
        raise Fm4TrackError(f"{target} already exists and was not made by Import FM4 tracks. Move it first.")
    old, mold = target.with_name("." + key + ".previous"), mtarget.with_name(mtarget.name + ".previous")
    for p in (old, mold):
        if p.exists():
            fm4cars._remove(p)
    had, mhad = target.exists(), mtarget.exists()
    try:
        if had:
            fm4cars._retry(target.rename, old)
        if mhad:
            fm4cars._retry(mtarget.rename, mold)
        fm4cars._move(str(staged), str(target))
        fm4cars._move(str(db_mod), str(mtarget))
    except BaseException:
        for t in (target, mtarget):
            if t.exists():
                fm4cars._remove(t)
        if had and old.exists():
            old.rename(target)
        if mhad and mold.exists():
            mold.rename(mtarget)
        raise
    fm4cars._remove(old)
    fm4cars._remove(mold)


# ---- Every start: the circuits beside Colorado (#1127) ------------------------------------------

def _write_circuit_file(path: Path, text: str, name: str):
    """circuit.txt with the name players see (the converter writes the rest)."""
    lines = [ln for ln in text.splitlines() if ln and not ln.startswith("name=")]
    _atomic_write(path, "\n".join(lines + [f"name={name}"]) + "\n")


def circuit_info(folder: Path) -> dict:
    """circuit.txt as a dict ({} when there is none)."""
    try:
        text = (folder / CIRCUIT_FILE).read_text(encoding="utf-8")
    except OSError:
        return {}
    out = {}
    for line in text.splitlines():
        k, eq, v = line.partition("=")
        if eq and k:
            out[k.strip()] = v.strip()
    return out


def _gamedb_of(mod_dir: Path):
    db = mod_dir / "media" / "db"
    if not db.is_dir():
        return None
    return next((p for p in db.iterdir() if p.name.lower() == "gamedb.slt"), None)


def _race_length(folder: Path):
    """The lap's length in metres from lap.txt ("length N"), or None."""
    try:
        for line in (folder / LAP_FILE).read_text(encoding="utf-8").splitlines()[:4]:
            if line.startswith("length "):
                return float(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def migrate(cfg, log=lambda _t: None) -> list:
    """Brings circuits imported before #1127 up to date without the disc: their database mod
    held a whole database whose row 317 (Colorado's free roam) was the circuit. Row 317 goes
    back to Colorado's, the circuit gets its own rows (tools/circuit_ids.json; a race row and
    its countdown when the import has a race route), the map profiles leave the mod (it loads
    with Colorado now) and circuit.txt is written. Never an error: a circuit that cannot be
    brought up to date is left out of the start (the game skips a folder without circuit.txt).
    A circuit.txt whose race row is not at its FM4 ribbon's id (tools/circuit_ids.py race_row:
    base + 1 + ribbon; Le Mans, AmalfiGP and NurburgringF1 have no ribbon 0) gets its rows
    again there. An FM1 circuit under FM4's key (old_fm1) is left out: it is to be imported
    again. Returns the names of the circuits it updated."""
    s = cfg.d.get("fm4_tracks")
    if isinstance(s, dict) and s.get("selected"):
        s["selected"] = ""  # "Drive in" is gone: nothing replaces Colorado any more
        cfg.save()
    done = []
    for info in installed(cfg):
        folder = Path(info["path"])
        key = info["key"]
        if old_fm1(info):
            log(f"FM4 circuit {key} ({info.get('name', key)}): {OLD_FM1}")
            continue
        have = circuit_info(folder) if (folder / CIRCUIT_FILE).is_file() else None
        try:
            ribbon = int((have or {}).get("ribbon") or info.get("ribbon") or 0)
        except (TypeError, ValueError):
            ribbon = 0
        if have is not None:
            try:
                paths.ensure_tools_importable()
                import circuit_ids
                if int(have.get("race_row") or 0) in (0, circuit_ids.race_row(key, ribbon)):
                    continue
            except Exception:  # an unknown circuit or ribbon: left as it is
                continue
        mod_dir = mods.mods_dir(cfg) / mod_folder(key)
        db_path = _gamedb_of(mod_dir)
        try:
            if db_path is None:
                raise Fm4TrackError("no database mod")
            paths.ensure_tools_importable()
            import fm4_track_mod
            db = sqlite3.connect(db_path)
            try:
                row = db.execute("SELECT MediaName, EnvironmentId, RibbonIndex FROM Tracks WHERE id=?",
                                 (FREE_ROAM_TRACK,)).fetchone()
                if row is None:
                    raise Fm4TrackError("its database has no row 317")
                if have is not None:  # rows of its own already: the race row moves to its ribbon's id
                    row = db.execute("SELECT MediaName, EnvironmentId, RibbonIndex FROM Tracks WHERE id=?",
                                     (int(have.get("free_row") or 0),)).fetchone()
                    if row is None:
                        raise Fm4TrackError("its database has no free-drive row")
                    track, env_id, layout = row
                elif (row[0] or "").lower() == "colorado":
                    env = db.execute("SELECT Id FROM Environments WHERE lower(MediaName)=?", (key,)).fetchone()
                    if env is None:
                        raise Fm4TrackError("its database has no environment of its own")
                    track, env_id, layout = info.get("folder", key), env[0], 0
                else:
                    track, env_id, layout = row
                    db.execute("UPDATE Tracks SET MediaName=?, EnvironmentId=?, RibbonIndex=? WHERE id=?",
                               (*COLORADO_317, FREE_ROAM_TRACK))
                route = mod_dir / "media" / "aiopenworld" / key / "ribbon_00" / "route_101.owt"
                length = _race_length(folder) if route.is_file() else None
                rows = fm4_track_mod.add_circuit_rows(db, key, track, env_id, layout, length, ribbon=ribbon)
                gamemodes = mod_dir / "media" / "gamemodes" / key
                if rows["race_row"]:
                    try:
                        fm4_track_mod.write_countdown(str(gamemodes), rows["race_dev"])
                    except (OSError, SystemExit):
                        db.execute("DELETE FROM Tracks WHERE id=?", (rows["race_row"],))
                        rows.update(race_row=0, race_dev="")
                db.commit()
            finally:
                db.close()
            _clear_dir(mod_dir / "media" / "ui")
            text = "".join(f"{k}={v}\n" for k, v in {
                "key": key, "source": info.get("source") or "FM4", "track": key, "environment": env_id, "layout": layout,
                "ribbon": ribbon, "free_row": rows["free_row"], "race_row": rows["race_row"],
                "race_dev": rows["race_dev"]}.items())
            _write_circuit_file(folder / CIRCUIT_FILE, text, info.get("name", key))
            done.append(info.get("name", key))
            log(f"FM4 circuit {key}: brought up to date for CIRCUITS (#1127)")
        except (Exception, SystemExit) as e:  # never a reason not to start: the circuit is left out
            log(f"FM4 circuit {key} could not be brought up to date: {e}")
    _clear_dir(mods.mods_dir(cfg) / OLD_MERGED_MOD)
    return done


def ready(cfg) -> list:
    """The imported circuits that can be mounted: those with a circuit.txt and a database that
    opens. One whose database does not is left out with its whole mod: its gamedb.slt must never
    be the last one the game loads."""
    out = []
    for i in installed(cfg):
        db = _gamedb_of(mods.mods_dir(cfg) / mod_folder(i["key"]))
        if (Path(i["path"]) / CIRCUIT_FILE).is_file() and not old_fm1(i) and db is not None and _readable_db(db):
            out.append(i)
    return out


def layout_row(value) -> int:
    """The race row of a circuit.txt race.NN line (row,length,reverse,cfg,name), or 0."""
    try:
        return int(str(value).split(",", 1)[0])
    except ValueError:
        return 0


def layouts_of(folder: Path) -> int:
    """How many layouts of an imported circuit can be raced (its circuit.txt race rows)."""
    info = circuit_info(folder)
    rows = {layout_row(v) for k, v in info.items() if k.startswith("race.")} - {0}
    return len(rows) or (1 if int(info.get("race_row") or 0) else 0)


def merge_db(base_db: Path, circuit_dbs, out_db: Path, log=lambda _t: None):
    """out_db: base_db (another mod's database, or the first circuit's) with every circuit's
    Environments row and own Tracks rows put in. circuit_dbs: [(gamedb.slt, circuit.txt dict)].
    A circuit whose environment id the base or an earlier circuit uses for another world is left
    out (the game then does not list it), never put over it."""
    out_db.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_db.with_name(out_db.name + ".tmp")
    shutil.copyfile(base_db, tmp)
    db = sqlite3.connect(tmp)
    try:
        # whatever the base had, 317 is Colorado's
        db.execute("UPDATE Tracks SET MediaName=?, EnvironmentId=?, RibbonIndex=? WHERE id=?",
                   (*COLORADO_317, FREE_ROAM_TRACK))
        env_have = {r[1] for r in db.execute("PRAGMA table_info(Environments)")}
        track_have = [r[1] for r in db.execute("PRAGMA table_info(Tracks)")]
        for track_db, info in circuit_dbs:
            # read first: a circuit whose database cannot be read is left out (its rows missing,
            # the game does not list it) and the others still load
            try:
                src = sqlite3.connect(f"file:{Path(track_db).as_posix()}?mode=ro", uri=True)
                try:
                    env_id = int(info.get("environment") or 0)
                    cols = [r[1] for r in src.execute("PRAGMA table_info(Environments)")]
                    env = src.execute("SELECT * FROM Environments WHERE Id=?", (env_id,)).fetchone()
                    tcols = [r[1] for r in src.execute("PRAGMA table_info(Tracks)")]
                    rows = []
                    # the free drive and main race rows, and each other layout's race row
                    # (race.NN=row,... lines, #1127)
                    ids = [int(info.get(k) or 0) for k in ("free_row", "race_row")]
                    ids += [layout_row(v) for k, v in info.items() if k.startswith("race.")]
                    for rid in dict.fromkeys(ids):
                        if rid < 2000:  # none, or one of the game's own
                            continue
                        row = src.execute("SELECT * FROM Tracks WHERE id=?", (rid,)).fetchone()
                        if row:
                            rows.append((rid, dict(zip(tcols, row))))
                finally:
                    src.close()
            except (sqlite3.Error, ValueError):
                continue
            if env and "MediaName" in cols:
                taken = db.execute("SELECT MediaName FROM Environments WHERE Id=?", (env_id,)).fetchone()
                mine = env[cols.index("MediaName")]
                if taken and (taken[0] or "").lower() != (mine or "").lower():
                    log(f"FM4 circuit {info.get('key', mine)} left out: its environment {env_id} is already "
                        f"{taken[0]}'s")
                    continue
            if env:
                pairs = [(c, v) for c, v in zip(cols, env) if c in env_have]
                db.execute(f"INSERT OR REPLACE INTO Environments ({','.join(c for c, _ in pairs)}) "
                           f"VALUES ({','.join('?' * len(pairs))})", [v for _, v in pairs])
            for rid, vals in rows:
                use = [c for c in track_have if c in vals]
                db.execute("DELETE FROM Tracks WHERE id=?", (rid,))
                db.execute(f"INSERT INTO Tracks ({','.join('[' + c + ']' for c in use)}) VALUES "
                           f"({','.join('?' * len(use))})", [vals[c] for c in use])
        db.commit()
    except BaseException:
        db.close()
        Path(tmp).unlink(missing_ok=True)
        raise
    else:
        db.close()
    os.replace(tmp, out_db)


def _readable_db(path: Path) -> bool:
    """Whether `path` opens as an SQLite database with a Tracks table."""
    try:
        con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
        try:
            return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='Tracks'").fetchone() is not None
        finally:
            con.close()
    except sqlite3.Error:
        return False


def _signature(paths_):
    parts = []
    for p in paths_:
        try:
            st = os.stat(p)
            parts.append(f"{p}|{st.st_size}|{st.st_mtime_ns}")
        except OSError:
            parts.append(f"{p}|-")
    return "\n".join(parts)


def mods_for(cfg, write=True, leave_out=(), log=lambda _t: None) -> list:
    """The mod folders to add after the player's mods: each ready circuit's own mod (game modes,
    race route), then .fm4-circuits-db: one database with every circuit's rows, over the
    database of a mod of the player's that changes it too (such as the FM4 cars; never one of
    `leave_out`, the mods this start leaves out, #1053) or else over the first circuit's own.
    Made again only when one of its sources changed."""
    circuits = ready(cfg)
    if not circuits:
        if write:
            _clear_dir(mods.mods_dir(cfg) / MERGED_MOD)
        return []
    out = [mod_folder(i["key"]) for i in circuits]
    sources = [(_gamedb_of(mods.mods_dir(cfg) / mod_folder(i["key"])), circuit_info(Path(i["path"]))) for i in circuits]
    base = None
    for m in mods.enabled(cfg):
        if "db/gamedb.slt" in m.names and m.folder not in leave_out:
            base = _gamedb_of(mods.mods_dir(cfg) / m.folder)
    base = base or sources[0][0]
    merged = mods.mods_dir(cfg) / MERGED_MOD
    out_db = merged / "media" / "db" / "gamedb.slt"
    if write:
        sig = _signature([base] + [p for p, _ in sources]) + "\n" + "\n".join(
            json.dumps(i, sort_keys=True) for _, i in sources) + f"\nformat {FORMAT}"
        stamp = merged / ".sources"
        try:
            current = stamp.read_text(encoding="utf-8") == sig and out_db.is_file()
        except OSError:
            current = False
        if not current:
            _clear_dir(merged)
            merge_db(base, sources, out_db, log)
            (merged / "mod.toml").write_text('name = "FM4 circuits: their database rows"\n', encoding="utf-8")
            stamp.write_text(sig, encoding="utf-8")
    return out + [MERGED_MOD]


def _clear_dir(p: Path):
    if os.path.lexists(p):
        if os.path.islink(p):
            os.unlink(p)
        else:
            shutil.rmtree(p, ignore_errors=True)


def configure(cfg, env: dict, args: list, unset: list, notes: list, write=True, log=lambda _t: None,
              leave_out=(), has_update=True):
    """Every start with circuits imported: the game mounts them all (--fm4_tracks_root) and their
    mods load last; the title screen's CIRCUITS loads one. Nothing at all without circuits.
    leave_out: the mods this start leaves out. has_update: the build runs with Title Update 4;
    without it the circuits stay out (CIRCUITS and their database are the title update's).
    Returns the keys of the circuits passed (an empty list for none)."""
    try:
        have = installed(cfg)
        if have and not has_update:
            notes.append("Your imported circuits need FH1's Title Update 4, which this build does not have: "
                         "they are left out.")
            if write:
                log("FM4 circuits left out of this start: the build has no Title Update 4")
                _clear_dir(mods.mods_dir(cfg) / MERGED_MOD)
            return []
        again = [i.get("name", i["key"]) for i in have if old_fm1(i)]
        if again:
            notes.append(f"{', '.join(again)}: {OLD_FM1} (Mods > Mods > Import FM1 tracks).")
        if write and have:
            migrate(cfg, log)
        circuits = ready(cfg)
        if not circuits:
            if write:
                _clear_dir(mods.mods_dir(cfg) / MERGED_MOD)
            return []
        return _configure(cfg, circuits, args, write, log, leave_out)
    except Exception as e:  # never a reason not to start: Colorado starts as without circuits
        log(f"FM4 circuits left out of this start: {e}")
        if write:
            _clear_dir(mods.mods_dir(cfg) / MERGED_MOD)
        return []


def _configure(cfg, circuits, args: list, write, log, leave_out=()) -> list:
    if write:
        for info in circuits:
            folder = Path(info["path"])
            spawn_file = folder / SPAWN_FILE
            try:
                with spawn_file.open(encoding="utf-8") as f:
                    saved_spawn = f.readline().strip()
            except FileNotFoundError:
                saved_spawn = ""
            spawn = saved_spawn or info.get("spawn")
            try:
                _ensure_festival_node(folder / "media" / "tracks" / info["key"], spawn)
            except Fm4TrackError as e:
                log(f"FM4 circuit {info['key']}: {e}")
            if not saved_spawn and spawn:
                _atomic_write(spawn_file, spawn + "\n")
    extra = mods_for(cfg, write, leave_out, log)
    for i, a in enumerate(args):
        if a.startswith("--forza_mods="):
            have = [] if a == "--forza_mods=" + mods.NONE else a.split("=", 1)[1].split("|")
            args[i] = "--forza_mods=" + "|".join([m for m in have if m and m not in extra] + extra)
    args.append(f"--fm4_tracks_root={store(cfg)}")
    return [i["key"] for i in circuits]


def drove_circuit(*logs) -> bool:
    """Whether the game's logs of a session (forza.log and the part it rolled over to
    forza.1.log, None when it did not) show a circuit's world loaded (circuits.cpp)."""
    for log_path in logs:
        if not log_path:
            continue
        try:
            with open(log_path, "rb") as f:
                for line in f:
                    if b"CIRCUITS: world " in line and b" loads (" in line:
                        return True
        except OSError:
            pass
    return False
