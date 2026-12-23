"""Import Forza Horizon 2's worlds into FH1 free roam from the player's own copies (#821, experimental).

Forza Horizon 2 Presents Fast & Furious (Xbox 360) is FH2's southern Europe cut to an area round
Nice; FH2's own world is the whole of it. tools/fh2ff_world.py makes either a world FH1's free
roam drives (docs/fh2ff-world.md); this runs it from the launcher and keeps the result where the
FM4 circuits are (fm4tracks.py). The Play page's "Drive in" chooses a world for the next start,
where it takes free roam's place (the circuits stand beside Colorado and are left out then):

  <data>/fm4-tracks/<key>/              the world (key "anthem" F&F's, "fh2" FH2's):
                                        media/tracks/Anthem (its archive, ribbon, collision, road
                                        network), its sound bank stand-ins, media/zipmanifest.xml,
                                        spawn.txt, track.json (kind fh2ff or fh2)
  <data>/mods/.fm4-track-<key>/         its database (free roam loads the world), game modes,
                                        lighting files and, with FH2's files, the map's art

What a start in it sets (configure): the game mounts the one folder (fm4_track_dir), its plain-file
switch for the world's changed files and the start on its road (FORZA_INSECURE_FILES,
FORZA_TRACK_SPAWN), and a circuit's collision and no-traffic switches off (FORZA_FM4_COL=0,
FORZA_TRACK_NO_TRAFFIC=0: the world's fm4_stream_blocks.txt, which sizes the game's streaming
pool, would turn them on): the world's collision streams as FH1's own does and traffic drives its
roads. The game folder is never changed; nothing is downloaded and nothing leaves this PC.
"""
import json
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

from . import fm4cars, fm4tracks, mods

FOLDER = "Anthem"                 # both worlds' folder (FH2's codename); the game's track key "anthem"
TOOL_KEY = "anthem"               # the tool's output: fm4-tracks/anthem and mods/fh2ff-anthem
TOOL_MOD = "fh2ff-anthem"
FORMAT = 2                        # 2: no lobby race off the zones (208 blank routes in 1)
STREAM_BLOCKS = "fm4_stream_blocks.txt"   # in the world's folder: the converter's count for the game
FF_TITLE, FH2_TITLE = 0x4D530AB5, 0x4D530AA4

# key: (track.json kind, name, the game's title id)
WORLDS = {"anthem": ("fh2ff", "Fast & Furious", FF_TITLE), "fh2": ("fh2", "Forza Horizon 2", FH2_TITLE)}
KINDS = {kind for kind, _, _ in WORLDS.values()}   # fm4tracks.WORLD_KINDS
COLORADO = "FH1's Colorado"
MERGED_MOD = ".fh2-world-db"       # another mod's database with the world's rows in it
KEY = "anthem"                    # F&F's (the first import)
KIND = WORLDS[KEY][0]
NAME = WORLDS[KEY][1]

EXPERIMENTAL = ("Experimental. What works: free roam in Fast & Furious's world (FH2's Nice and its "
                "coast) or Forza Horizon 2's whole world, with their roads, buildings, lighting and "
                "collision, traffic on their roads, the minimap and, with FH2's files, the full map. Not "
                "yet: their own events and sounds (FH1's Colorado ones stand in), and FH2's far east "
                "(past about 8 km east of its centre FH1 does not stream it). Single player, or online "
                "free roam with players who chose the same world (Online settings as for Colorado). Your "
                "save is backed up first.")


EXPERIMENTAL_SHORT = ("Experimental: free roam in the world, with traffic (no events of its own yet; FH1's "
                      "sounds stand in). Single player, or online free roam with players who chose the same world. "
                      "Your save is backed up first.")


class Fh2ffError(fm4tracks.Fm4TrackError):
    pass


def _world(root: Path):
    return fm4cars._find_ci(root, "media", "tracks", FOLDER)


def _title(root: Path):
    xex = fm4cars._find_ci(root, "default.xex")
    return fm4cars._xex_title(xex) if xex and xex.is_file() else None


def disc_root(folder, key=KEY) -> Path:
    """The folder of the game's files (the one with media/) for world `key`, from the folder the
    player chose: that one or a folder in it. Raises Fh2ffError in plain words when it is not that
    game's (its default.xex names the game when it is there)."""
    _, name, title = WORLDS[key]
    game = "Forza Horizon 2 Presents Fast & Furious" if key == "anthem" else name
    p = Path(folder)
    wrong = None
    for root in [p] + ([c for c in sorted(p.iterdir()) if c.is_dir()] if p.is_dir() else []):
        world = _world(root)
        if not (world and (world / "bin.zip").is_file() and fm4cars._find_ci(world, "Ribbon_00")
                and fm4cars._find_ci(root, "media", "db", "gamedb.slt")):
            continue
        found = _title(root)
        if found is not None and found != title:
            # the other game's folder: the one asked for may be beside it in the chosen folder
            wrong = wrong or next((n for _, n, t in WORLDS.values() if t == found),
                                  f"another game (title id {found:08X})")
            continue
        return root
    if wrong:
        raise Fh2ffError(f"{p} holds {wrong}'s files, not {game}'s.")
    raise Fh2ffError(f"{p} does not hold {game}'s files (media/tracks/Anthem with its bin.zip and "
                     "Ribbon_00, and media/db/gamedb.slt). Choose the folder of the game's files, as "
                     "extracted from your own copy.")


def fh2_root(folder, optional=True):
    """FH2's own files (for its road types and map art), or None when the player chose none
    (`optional`: Fast & Furious's import can do without them; FH2's own cannot)."""
    if not folder:
        return None
    root = disc_root(folder, "fh2")
    if fm4cars._find_ci(root, "media", "ui", "textures", "Horizon.zip") is None:
        raise Fh2ffError(f"{folder} does not look like Forza Horizon 2's files (no media/ui/textures/Horizon.zip). "
                         + ("Choose FH2's folder, or none." if optional else "Choose the folder of FH2's files."))
    return root


def installed(cfg, key=KEY):
    info = fm4tracks.find(cfg, key)
    return info if info and info.get("kind") == WORLDS[key][0] else None


def build(cfg, ff_folder, fh2_folder=None, progress=lambda f, text: None, cancelled=lambda: False,
          runner=fm4tracks.run_tool, key=KEY):
    """Converts a world (key "anthem": F&F's from ff_folder, with FH2's road types and map art
    from fh2_folder when given; "fh2": FH2's own from ff_folder) and installs it in place of an
    earlier import of it (kept until the new one is complete). Returns a message for the player."""
    kind, name, _ = WORLDS[key]
    if key == "fh2":
        src = fh2 = fh2_root(ff_folder, optional=False)
    else:
        src, fh2 = disc_root(ff_folder), fh2_root(fh2_folder)
    game = Path(cfg.game_files())
    if not (game / "default.xex").is_file() or not (game / "media" / "zipmanifest.xml").is_file():
        raise Fh2ffError("FH1's game files are not set up yet: open Setup first.")
    update = fm4cars._update_root(cfg)
    if update is None:
        raise Fh2ffError("FH1's Title Update 4 (its media.zip) was not found: the world needs the Title "
                         "Update 4 build. Set it up in Setup.")
    root = fm4tracks.store(cfg)
    root.mkdir(parents=True, exist_ok=True)
    have = fm4tracks.find(cfg, key)
    if have and have.get("kind") != kind:
        raise Fh2ffError(f"An imported circuit is named {key} already: remove it first.")
    # FH2's archive stores a file once for each zone that streams it: the world takes about a
    # third of it; F&F's about its size
    fm4tracks._need_space(root, fm4tracks._tree_size(_world(src)) * (1 if key == "fh2" else 3))
    work = Path(tempfile.mkdtemp(prefix=".work-", dir=root))
    lines = [0]

    def say(line):
        lines[0] += 1  # the tool prints some 25 lines; the bar moves with them
        progress(min(0.95, lines[0] / 30), line[:120])
    try:
        out = work / "out"
        progress(0.0, f"Converting {name}'s world (a few minutes)…")
        runner(fm4tracks.tool_command("fh2ff_world.py", "build", src, game, Path(update) / "media.zip", out,
                                      *(("--fh2", fh2) if fh2 else ())),
               fm4tracks._tool_env(), say, cancelled)
        staged = out / "fm4-tracks" / TOOL_KEY
        mod = out / "mods" / TOOL_MOD
        if not fm4cars._find_ci(staged, "media", "tracks", FOLDER) or not (mod / "media" / "db" / "gamedb.slt").is_file():
            raise Fh2ffError("The converter did not write the world and its database.")
        try:
            spawn = (staged / fm4tracks.SPAWN_FILE).read_text(encoding="utf-8").splitlines()[0].strip()
        except (OSError, IndexError):
            raise Fh2ffError("The converter found no start on the world's roads.") from None
        (mod / "mod.toml").write_text(f'name = "{name} world"\ndescription = "Made by Import {name} from '
                                      'your own copies of the games. Never share it."\n', encoding="utf-8")
        info = {"format": FORMAT, "kind": kind, "key": key, "folder": FOLDER, "name": name, "ribbon": 0,
                "spawn": spawn, "fh2": fh2 is not None, "imported": time.strftime("%Y-%m-%d %H:%M"),
                "size": fm4tracks._tree_size(staged) + fm4tracks._tree_size(mod)}
        (staged / fm4tracks.MARKER).write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        if cancelled():
            from .fetch import Cancelled
            raise Cancelled()
        fm4tracks._publish(cfg, key, staged, mod)
    finally:
        fm4cars._remove(work)
    progress(1.0, "Imported.")
    return (f"Imported {name}'s world ({fm4tracks.size_text(info['size'])})"
            + ("" if fh2 else ", without FH2's map art and road types (choose FH2's files too to add them)")
            + ". Choose it on the Play page to drive it (experimental).")


def world_room(room: str, key: str) -> str:
    """The server room of a world: the player's own room (Settings > Online, "" the default one)
    with the world's key. Players meet only others in their room, so those in a world meet each
    other and never the players in Colorado. The game keeps the first 32 bytes of the UTF-8
    string (kernel/identity.cpp), so the player's room is cut by its bytes, never in the middle of
    a letter: the "+key" ending always reaches the server, which keeps no results from a world."""
    from .config import scalar_text     # a lone surrogate (launcher.json edited by hand) as U+FFFD (#1248)
    ending = ("+" + key).encode("utf-8")[:32]
    kept = scalar_text(room).encode("utf-8")[:32 - len(ending)].decode("utf-8", errors="ignore")
    return kept + ending.decode("utf-8", errors="ignore")


def worlds(cfg) -> list:
    return [i for i in fm4tracks.imports(cfg) if fm4tracks.is_world(i)]


def selected(cfg) -> str:
    """The world chosen for Play ("" for Colorado). A choice whose import is gone is Colorado."""
    s = cfg.d.get("fh2_worlds")
    key = s.get("selected", "") if isinstance(s, dict) else ""
    return key if any(i["key"] == key for i in worlds(cfg)) else ""


def select(cfg, key: str):
    if key and not any(i["key"] == key for i in worlds(cfg)):
        raise Fh2ffError(f"{key} is not imported.")
    s = cfg.d.get("fh2_worlds")
    if not isinstance(s, dict):
        s = cfg.d["fh2_worlds"] = {}
    s["selected"] = key or ""
    cfg.save()


def choices(cfg) -> list:
    """[(key, label)] for the picker: Colorado first."""
    return [("", COLORADO)] + [(i["key"], f"{i['name']} (experimental)") for i in worlds(cfg)]


def merge_db(base_db: Path, world_db: Path, out_db: Path):
    """out_db: base_db (another mod's database) with the world's rows put in: its Environments
    row, free roam's Tracks row 317 on it, and the Tracks rows of its own environment (its races
    and arenas, tools/fh2ff_world.py)."""
    src = sqlite3.connect(f"file:{world_db.as_posix()}?mode=ro", uri=True)
    try:
        free = src.execute("SELECT MediaName, EnvironmentId, RibbonIndex FROM Tracks WHERE id=?",
                           (fm4tracks.FREE_ROAM_TRACK,)).fetchone()
        if not free:
            raise Fh2ffError("The world's database has no free roam row: import it again.")

        def rows(table, where, values):
            cur = src.execute(f"SELECT * FROM {table} WHERE {where}", values)
            names = [c[0] for c in cur.description]
            return [dict(zip(names, r)) for r in cur]
        env = rows("Environments", "Id=?", (free[1],))
        own = rows("Tracks", "EnvironmentId=? AND MediaName=? AND id<>?", (free[1], free[0], fm4tracks.FREE_ROAM_TRACK))
    finally:
        src.close()
    out_db.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(base_db, out_db)
    db = sqlite3.connect(out_db)
    try:
        for table, key, new in (("Environments", "Id", env), ("Tracks", "id", own)):
            have = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
            for row in new:
                use = [c for c in have if c in row]
                db.execute(f"DELETE FROM {table} WHERE {key}=?", (row[key],))
                db.execute(f"INSERT INTO {table} ({','.join('[' + c + ']' for c in use)}) VALUES "
                           f"({','.join('?' * len(use))})", [row[c] for c in use])
        db.execute("UPDATE Tracks SET MediaName=?, EnvironmentId=?, RibbonIndex=? WHERE id=?",
                   (*free, fm4tracks.FREE_ROAM_TRACK))
        db.commit()
    finally:
        db.close()


def mods_for(cfg, key, write=True, leave_out=()) -> list:
    """The mod folders to add after the player's mods: the world's own, then, when a mod of the
    player's changes the database too (such as the FM4 cars; never one of `leave_out`, the mods
    this start leaves out), that database with the world's rows in it."""
    out = [fm4tracks.mod_folder(key)]
    root = mods.mods_dir(cfg)
    world_db, merged = fm4tracks._gamedb_of(root / out[0]), root / MERGED_MOD
    other = None
    for m in mods.enabled(cfg):
        if "db/gamedb.slt" in m.names and m.folder not in leave_out:
            other = root / m.folder
    if write:
        fm4tracks._clear_dir(merged)
    if other is None or world_db is None:
        return out
    if write:
        merge_db(fm4tracks._gamedb_of(other), world_db, merged / "media" / "db" / "gamedb.slt")
        (merged / "mod.toml").write_text(f'name = "The world\'s database over {other.name}"\n', encoding="utf-8")
    return out + [MERGED_MOD]


def configure(cfg, env: dict, args: list, notes: list, write=True, leave_out=()) -> str:
    """A start in the world chosen on the Play page: the game mounts its folder in free roam's
    place (--fm4_track_dir), its mod loads last and its switches are set. Nothing at all for
    Colorado. Returns the world's key, "" for Colorado."""
    key = selected(cfg)
    if not key:
        if write:
            fm4tracks._clear_dir(mods.mods_dir(cfg) / MERGED_MOD)
        return ""
    info = fm4tracks.find(cfg, key)
    extra = mods_for(cfg, key, write, leave_out)
    for i, a in enumerate(args):
        if a.startswith("--forza_mods="):
            have = [] if a == "--forza_mods=" + mods.NONE else a.split("=", 1)[1].split("|")
            args[i] = "--forza_mods=" + "|".join([m for m in have if m not in extra] + extra)
    args.append(f"--fm4_track_dir={info['path']}")
    # no Discord activity: it would name an area of Colorado
    if not any(a.startswith("--discord_presence") for a in args):
        args.append("--discord_presence=false")
    _switches(info, env, notes, room=str(cfg.settings.get("live_room", "") or ""))
    if fm4tracks.installed(cfg):
        notes.append("Your imported circuits (CIRCUITS) are left out of a start in this world.")
    return key


def _switches(info, env: dict, notes: list, room=""):
    """The variables of a start in a world, and its note. The server chosen in the Online settings stays: the game's Single Player and its online free
    roam both start on the world's road (the game's teleport hook places the car, hooks/
    fm4_track.cpp). The world has a room of its own (world_room), also in an offline start: the
    pause menu can join a server from it."""
    env["FORZA_INSECURE_FILES"] = "zipmanifest.xml|\\tracks\\" + FOLDER.lower() + "\\"
    if info.get("spawn"):
        env["FORZA_TRACK_SPAWN"] = info["spawn"]
    env["FORZA_FM4_COL"] = "0"
    env["FORZA_TRACK_NO_TRAFFIC"] = "0"
    # the game reads those two "0"s as off only in a world that has its streaming-block count
    # (hooks/fm4_track.cpp); an import from before the converter wrote it has none
    if info.get("path") and not fm4cars._find_ci(Path(info["path"]), "media", "tracks", FOLDER, STREAM_BLOCKS):
        notes.append(f"{info.get('name', NAME)}'s world was imported by an earlier version and has no "
                     "collision or traffic that way: import it again on the Mods page.")
    elif int(info.get("format", 1)) < FORMAT:
        notes.append(f"{info.get('name', NAME)}'s world was imported by an earlier version and has races that "
                     "do not work: import it again on the Mods page. Online, everyone in a room needs the "
                     "same version.")
    online = bool(env.get("FORZA_SERVER"))
    env["FORZA_ROOM"] = world_room(room, str(info.get("key", KEY)))
    notes.append(f"Starting in {info.get('name', NAME)}'s world (experimental, "
                 + ("online: Multiplayer's free roam meets only players who started in this world too"
                    if online else "offline") + "). Choose FH1's Colorado on the Play page to drive in "
                 "Colorado again.")
