#!/usr/bin/env python3
"""Make a mod that puts a Forza Motorsport 4 circuit into Forza Horizon 1, from the player's
own copies of both games (#648, "The Festival": FM4 tracks inside FH1).

Usage:
  tools/fm4_track_mod.py FM4_TRACK_DIR FH1_UPDATE_MEDIA_ZIP OUT_MOD_DIR
      [--fm4-db FM4_GAMEDB] [--circuit] [--layout N] [--fh1-disc DIR] [--loose DIR]
      [--fm4-ai DIR] [--all-layouts]

  FM4_TRACK_DIR         the circuit's folder on the FM4 disc, e.g. <disc1>/Media/tracks/Suzuka
  FH1_UPDATE_MEDIA_ZIP  FH1's Title Update 4 media.zip (its db/gamedb.slt is the base)
  OUT_MOD_DIR           the mod folder to write (e.g. <user data>/mods/FM4Suzuka); replaced
  --fm4-db              FM4's media/db/gamedb.slt: copies the circuit's Environments row (FH1
                        still has FM4's Suzuka Tracks rows, 37-39, but not their environment)
  --circuit             the circuit's own world (#1127): its Tracks rows (ids from
                        tools/circuit_ids.json, a free-drive row copied from Colorado's free
                        roam row 317 and, with a race route, a race row copied from Colorado's
                        race row 96), written beside FH1's rows: row 317 stays Colorado's. The
                        title screen's CIRCUITS menu loads them. The layout becomes ribbon 0
                        and circuit.txt (the rows, for the game) is written into OUT_MOD_DIR
  --layout N            the circuit's ribbon (FM4 layout) for --circuit, default 0
  --fh1-disc DIR        FH1's disc folder (with media/gamemodes.zip): the FH1-only files of a
                        track are added (empty forms, Colorado's ambience settings) and, with
                        --circuit, FH1's Colorado game modes (cutscenes, activities...) as the
                        circuit's own, which the open world needs to load at all, and the
                        race row's countdown (cutscenes_<DevName>.xml)
  --loose DIR           with --fh1-disc: where to write the files that must be loose files of
                        the game folder (the track's sound banks, FMOD opens them by path)
  --fm4-ai DIR          with --fh1-disc and --circuit: FM4's Media/AI/Tracks folder. The
                        circuit's road network and its race route are written from the
                        layout's AI line (tools/fm4_routes.py). The step is optional: whatever
                        goes wrong in it, the circuit is converted without them
  --all-layouts         with --fm4-ai and --fm4-db: every lap layout of the circuit (FM4's
                        Tracks rows with RibbonConfiguration 0) gets a race too: its route 101
                        in its own ribbon's folders, its race row (tools/circuit_ids.json, by
                        FM4 ribbon) and countdown. Without it only the main layout races.
                        circuit.txt lists each race as race.NN=row,length,reverse,cfg,name

What the mod holds, at the paths FH1 builds for a track (docs/modding.md):
  media/tracks/<name>/bin/...      the members of the circuit's bin.zip (FH1 mounts a track's
                                   bin.zip at tracks\\<name>\\bin\\), decompressed
  media/tracks/<name>/...          the loose files: TrackSettings*.xml, <name>_ribbonNN.sh,
                                   Ribbon_NN/ (PVS, collision, crowd, cameras, CollObjs.xml)
  media/tracks/<name>/<name>.nav   (--fm4-ai) the road network, with <name>.owr and .oww, and
                                   ribbon_00/trackroute101.xml, the race route's places
  media/aiopenworld/<name>/ribbon_00/route_101.owt   (--fm4-ai) the race route's line
  .../ribbon_NN/trackroute101.xml, route_101.owt    (--all-layouts) each more layout's route
  media/db/gamedb.slt              the update's database with the environment row added (and,
                                   with --circuit, the circuit's own Tracks rows)
  circuit.txt                      (--circuit) the circuit's rows for the game: key=value lines
  media/gamemodes/<name>/...       (--fh1-disc) stand-ins: FH1's gamemodes/Colorado files

The files are the player's own and stay on their PC: never share the mod.

Next: tools/fm4_pvs.py converts the circuit's visibility data and writes the track archive
FH1 streams it from; see there for running it.
"""
import argparse
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
UNXMEM = os.path.join(HERE, "unxmem")


def data_offset(info, fh):
    """Where a member's data starts. FH1's archives have no local headers: the 0x1123 extra
    field of the central directory gives the data offset; FM4's are plain zips."""
    off, ex, p = None, info.extra, 0
    while p + 4 <= len(ex):
        tag, ln = struct.unpack("<HH", ex[p:p + 4])
        if tag == 0x1123 and ln >= 4:
            off = struct.unpack("<I", ex[p + 4:p + 8])[0]
        p += 4 + ln
    if off is None:
        fh.seek(info.header_offset)
        h = fh.read(30)
        n, m = struct.unpack("<HH", h[26:30])
        off = info.header_offset + 30 + n + m
    return off


def member_data(zip_path, zf, info, fh, tmp):
    """The member's decompressed bytes (data_offset: FH1's archives or plain zips)."""
    fh.seek(data_offset(info, fh))
    raw = fh.read(info.compress_size)
    if info.compress_type == 0:
        return raw
    if info.compress_type != 21:
        return zf.read(info)
    if not os.path.exists(UNXMEM):  # no tools/unxmem (players): the Python decoder, slower
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import fxobj_shaders
        data = fxobj_shaders.decode_xmem(raw, info.file_size)
        if len(data) != info.file_size:
            raise SystemExit(f"{info.filename}: decoded {len(data)} bytes of {info.file_size}")
        return data
    src, dst = os.path.join(tmp, "m.lzx"), os.path.join(tmp, "m.out")
    with open(src, "wb") as f:
        f.write(raw)
    subprocess.run([UNXMEM, src, dst, str(info.file_size)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(dst, "rb") as f:
        data = f.read()
    if len(data) != info.file_size:
        raise SystemExit(f"{info.filename}: decoded {len(data)} bytes of {info.file_size}")
    return data


def find_member(zip_path, name):
    zf = zipfile.ZipFile(zip_path)
    for info in zf.infolist():
        if info.filename.replace("\\", "/").lower() == name:
            return zf, info
    raise SystemExit(f"{zip_path} has no {name}")


COLORADO_FREE_ROAM = 317   # TU4's free-roam row: the template of a circuit's free-drive row
COLORADO_RACE = 96         # FR02's race row (Colorado): the template of a circuit's race rows
RACE_ROUTE = 101           # the race route the import writes (fm4_routes.RACE_ROUTE)


def write_db(update_zip, out_db, track, fm4_db, tmp):
    """The update's database with the circuit's Environments row; returns its environment id."""
    zf, info = find_member(update_zip, "db/gamedb.slt")
    with open(update_zip, "rb") as fh:
        data = member_data(update_zip, zf, info, fh, tmp)
    os.makedirs(os.path.dirname(out_db), exist_ok=True)
    with open(out_db, "wb") as f:
        f.write(data)
    db = sqlite3.connect(out_db)
    try:
        return add_environment(db, track, fm4_db)
    finally:
        db.commit()
        db.close()


def add_environment(db, track, fm4_db):
    cols = [r[1] for r in db.execute("PRAGMA table_info(Environments)")]
    env = None
    if fm4_db:
        src = sqlite3.connect(f"file:{fm4_db}?mode=ro", uri=True)
        src_cols = [r[1] for r in src.execute("PRAGMA table_info(Environments)")]
        row = src.execute("SELECT * FROM Environments WHERE MediaName LIKE ?", (track,)).fetchone()
        if row:
            env = dict(zip(src_cols, row))
        src.close()
    if env is None:
        # FH1 keeps the circuit's Tracks rows; their EnvironmentId names the FM4 environment.
        r = db.execute("SELECT EnvironmentId FROM Tracks WHERE MediaName LIKE ? LIMIT 1",
                       (track,)).fetchone()
        if not r:
            raise SystemExit(f"no Environments row for {track}: pass --fm4-db")
        env = {"Id": r[0], "MediaName": track, "ThumbImageName": track, "CountryId": 10}
    env["ShowOnMap"] = 0  # not a pin on FH1's map
    taken = db.execute("SELECT MediaName FROM Environments WHERE Id=?", (env["Id"],)).fetchone()
    if taken and taken[0].lower() != track.lower():
        raise SystemExit(f"FH1's environment {env['Id']} is {taken[0]}: FM4's id clashes")
    names = [c for c in cols if c in env]
    db.execute(f"INSERT OR REPLACE INTO Environments ({','.join(names)}) VALUES "
               f"({','.join('?' * len(names))})", [env[c] for c in names])
    print(f"Environments {env['Id']} = {track}")
    return env["Id"]


def race_dev_name(key, source="FM4", ribbon=0):
    """The race row's DevName (by FM4's ribbon number); the game reads its countdown from
    cutscenes_<DevName>.xml."""
    name = key.upper()
    if name.startswith(source):  # fm1tokyo: FM1_TOKYO_FULL
        name = name[len(source):]
    return f"{source}_{name}_{'FULL' if ribbon == 0 else f'LAYOUT{ribbon}'}"


def _copy_row(db, template, changes):
    cols = [r[1] for r in db.execute("PRAGMA table_info(Tracks)")]
    row = db.execute("SELECT * FROM Tracks WHERE id=?", (template,)).fetchone()
    if row is None:
        raise SystemExit(f"the database has no Tracks row {template} to copy")
    values = dict(zip(cols, row))
    values.update({k: v for k, v in changes.items() if k in values})
    db.execute("DELETE FROM Tracks WHERE id=?", (changes["id"],))
    db.execute(f"INSERT INTO Tracks ({','.join('[' + c + ']' for c in cols)}) VALUES "
               f"({','.join('?' * len(cols))})", [values[c] for c in cols])


def add_circuit_rows(db, key, track, env_id, layout=0, race_length=None, source=None, ids=None,
                     ribbon=None):
    """The circuit's own Tracks rows (#1127), never a change of FH1's: a free-drive row (row
    317's columns on the circuit's world, as the #1127 spike loaded it) and, when the circuit
    has a race route (race_length), a race row (FR02's Colorado race row 96 with the circuit's
    world, route 101 and the lap's start and finish: the spike's proven race row; VisibleInMP 0,
    so it never shows in the multiplayer lists). `layout` is the FH1 ribbon the world loads,
    `ribbon` FM4's own ribbon number of that layout (default `layout`): the race row's id is
    the circuit's base + 1 + ribbon (tools/circuit_ids.py race_row), so it never moves when
    more layouts are imported. Returns {free_row, race_row, race_dev}."""
    if ribbon is None:
        ribbon = layout
    import circuit_ids
    source = source or circuit_ids.source_of(key)
    if ids is None:
        ids = circuit_ids.block_of(key)
        race_id = circuit_ids.race_row(key, ribbon) if race_length else 0
    else:
        race_id = ids[1][ribbon] if race_length else 0
    free, races = ids
    _copy_row(db, COLORADO_FREE_ROAM, {"id": free, "MediaName": track, "EnvironmentId": env_id,
                                       "RibbonIndex": layout})
    out = {"free_row": free, "race_row": 0, "race_dev": ""}
    print(f"Tracks {free} (free drive) = {track} ribbon {layout}")
    for stale in races:
        db.execute("DELETE FROM Tracks WHERE id=?", (stale,))
    if race_length:
        dev = race_dev_name(key, source, ribbon)
        _copy_row(db, COLORADO_RACE, {
            "id": race_id, "MediaName": track, "EnvironmentId": env_id, "RouteId": RACE_ROUTE,
            "RibbonIndex": layout, "ReverseIndex": 0, "RibbonConfiguration": 0,
            "SurfaceTypeRibbonConfiguration": 0, "VisibleInMP": 0, "StartLine": 0.0,
            "FinishLine": 1.0, "Length": int(round(race_length)), "DevName": dev, "DevOnly": 0})
        out.update(race_row=race_id, race_dev=dev)
        print(f"Tracks {race_id} (race, FM4 ribbon {ribbon}, route {RACE_ROUTE}) = {track}, {race_length:.0f} m, {dev}")
    return out


def add_layout_row(db, key, track, env_id, ribbon, race_length, source="FM4", source_ribbon=None):
    """The race row of one more lap layout ("all layouts", #1127): FR02's row 96 as the main
    layout's (add_circuit_rows) on FM4 ribbon `ribbon` (its id the ribbon's,
    tools/circuit_ids.py race_row; RibbonIndex the ribbon, whose folders hold its route 101).
    ReverseIndex is `source_ribbon` (default the ribbon), as in FM4's own rows: FH1 loads the
    layout's collision and scenery (Ribbon_NN\\<track>_track_NN.col, <track>_NN.hex) from that
    ribbon (CTrackManager::StartFullLoad's m_SourceRibbon), its route and objects from RibbonIndex.
    Returns {race_row, race_dev}; raises circuit_ids.UnknownCircuit for a ribbon whose
    overflow key is not in the table."""
    if source_ribbon is None:
        source_ribbon = ribbon
    import circuit_ids
    race_id = circuit_ids.race_row(key, ribbon)
    dev = race_dev_name(key, source, ribbon)
    _copy_row(db, COLORADO_RACE, {
        "id": race_id, "MediaName": track, "EnvironmentId": env_id, "RouteId": RACE_ROUTE,
        "RibbonIndex": ribbon, "ReverseIndex": source_ribbon, "RibbonConfiguration": 0,
        "SurfaceTypeRibbonConfiguration": 0, "VisibleInMP": 0, "StartLine": 0.0,
        "FinishLine": 1.0, "Length": int(round(race_length)), "DevName": dev, "DevOnly": 0})
    print(f"Tracks {race_id} (race, FM4 ribbon {ribbon}, world of ribbon {source_ribbon}, route {RACE_ROUTE}) = "
          f"{track}, {race_length:.0f} m, {dev}")
    return {"race_row": race_id, "race_dev": dev}


def layout_line(row, length, reverse, cfg=0, name=""):
    """circuit.txt's race.NN value: race row, lap length in metres, reverse 0/1, FM4's ribbon
    configuration, name (FM4's own names are string ids: empty for now)."""
    return f"{row},{int(round(length or 0))},{1 if reverse else 0},{cfg},{name}"


COUNTDOWN_SOURCE = "festival_plns_006"   # FR02's race (Colorado row 96): its cutscenes file


def write_countdown(gamemodes_dir, dev):
    """cutscenes/tracks/cutscenes_<dev>.xml in the circuit's game modes: FR02's pre-race
    countdown under the race row's DevName (the race shows no countdown without it). The
    source is the copy of Colorado's game modes the circuit already has. Returns the path."""
    folder = os.path.join(gamemodes_dir, "cutscenes", "tracks")
    src = os.path.join(folder, f"cutscenes_{COUNTDOWN_SOURCE}.xml")
    with open(src, encoding="utf-8", errors="replace", newline="") as f:
        text = f.read()
    name = COUNTDOWN_SOURCE.upper()
    m = re.search(r'<Cutscene name="prerace_countdown_' + name + r'".*?</Cutscene>', text, re.S)
    if not m:
        raise SystemExit(f"{src} has no countdown cutscene")
    body = "<CutsceneManager>\n" + m.group(0).replace(name, dev) + "\n</CutsceneManager>\n"
    out = os.path.join(folder, f"cutscenes_{dev.lower()}.xml")
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write(body)
    print(f"countdown {os.path.basename(out)}")
    return out


def write_circuit_txt(path, fields):
    """circuit.txt: the circuit's rows for the game (forza-recomp/src/platform/circuits.h)."""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for k, v in fields.items():
            f.write(f"{k}={v}\n")


def copy_gamemodes(fh1_disc, update_zip, out_dir, tmp):
    """FH1's GameModes\\Colorado\\ (the disc's, then the title update's copies) as the
    circuit's: the free-roam game builds GameModes\\<environment>\\... paths and faults on
    a missing cutscenes_default_freeroam.xml."""
    count = 0
    for zip_path, prefix in ((os.path.join(fh1_disc, "media", "gamemodes.zip"), "colorado/"),
                             (update_zip, "gamemodes/colorado/")):
        zf = zipfile.ZipFile(zip_path)
        with open(zip_path, "rb") as fh:
            for info in zf.infolist():
                name = info.filename.replace("\\", "/")
                if info.is_dir() or not name.lower().startswith(prefix):
                    continue
                dst = os.path.join(out_dir, *name[len(prefix):].lower().split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(member_data(zip_path, zf, info, fh, tmp))
                count += 1
    print(f"{count} game mode files from Colorado")


# Files every FH1 track has and FM4's circuits lack, written empty (FH1's own UI levels ship
# the same empty forms): the open world reads them without checking that they opened.
EMPTY_TRACK_FILES = {
    "PhysicsDefinitions.bin": b"\0\0\0\0",
    "PVSZoneSpeeds.dat": struct.pack(">f", 120.0),
    "SmashableObjectTypes.xml": b"<SmashableObjectTypes>\n</SmashableObjectTypes>\n",
}
EMPTY_RIBBON_FILES = {
    "ParticleEmitters.xml": b'<?xml version="1.0" encoding="utf-8"?>\n<ParticleEmitters />\n',
    "SmashableEffects.xml": b'<?xml version="1.0" encoding="utf-8"?>\n<Track />\n',
    "GameObjs.xml": b'<?xml version="1.0" ?>\n<GameObjs>\n</GameObjs>\n',
    "PostProcessingZones.xml":
        b'<?xml version="1.0" encoding="utf-8" ?>\n<PostProcessingZones>\n</PostProcessingZones>\n',
}


def add_stand_ins(root, track, fh1_disc, loose):
    """The FH1-only files of a track: empty ones, and Colorado's audio (ambience, reverb and
    sound bank settings, the ambience sound banks) under the circuit's name."""
    count = 0
    def put(path, data):
        nonlocal count
        if os.path.exists(path):
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        count += 1
    for name, data in EMPTY_TRACK_FILES.items():
        put(os.path.join(root, name.lower()), data)
    ribbons = sorted(d for d in os.listdir(root) if d.lower().startswith("ribbon_"))
    for ribbon in ribbons:
        for name, data in EMPTY_RIBBON_FILES.items():
            put(os.path.join(root, ribbon, name.lower()), data)
    colorado = os.path.join(fh1_disc, "media", "tracks", "colorado")
    for kind in ("ambience", "reverb", "soundbank_lookup"):
        src = os.path.join(colorado, f"colorado_{kind}.xml")
        if os.path.exists(src):
            with open(src, "rb") as f:
                put(os.path.join(root, f"{track}_{kind}.xml".lower()), f.read())
    # The ambience names Colorado's sound banks, which FMOD opens by path from the track's
    # audio folder. They cannot be mod files: a file of the title update's archive makes the
    # game open update:\media\audio\... as a loose file, and its failure is the game's
    # fatal "title update file" error. They go to a folder of loose files instead, to lay
    # over the game folder (--loose).
    if not loose:
        print(f"{count} stand-in files (no --loose: the track's sound banks are missing)")
        return
    audio_src = os.path.join(fh1_disc, "media", "audio", "tracks", "colorado")
    audio_dst = os.path.join(loose, "media", "audio", "tracks", track)
    for n in os.listdir(audio_src):
        src = os.path.join(audio_src, n)
        if os.path.isfile(src):
            with open(src, "rb") as f:
                put(os.path.join(audio_dst, n.lower()), f.read())
    ribbon_xml = os.path.join(audio_src, "Ribbon_00", "ColoradoRibbon_00.xml")
    for ribbon in ribbons:
        with open(ribbon_xml, "rb") as f:
            put(os.path.join(audio_dst, ribbon.lower(), f"{track}{ribbon}.xml".lower()), f.read())
    print(f"{count} stand-in files")


def fm4_ribbon(track_dir, layout):
    """FM4's ribbon the circuit's world comes from: the layout, or the circuit's first ribbon
    when it has no ribbon 0 (ribbon_as_zero)."""
    nums = sorted(int(d[7:]) for d in os.listdir(track_dir) if re.fullmatch(r"(?i)ribbon_\d\d", d))
    return layout if not nums or 0 in nums or layout in nums else nums[0]


def fm4_layouts(fm4_db, track):
    """[(FM4 ribbon, reverse 0/1)] of the circuit's lap layouts in FM4's database (Tracks rows of
    the circuit with RibbonConfiguration 0: a lap with a standing start; 1, 2 and 3 are rolling
    starts, point to point stages and drag strips), by ribbon. [] without the database."""
    if not fm4_db:
        return []
    try:
        src = sqlite3.connect(f"file:{fm4_db}?mode=ro", uri=True)
        try:
            rows = src.execute("SELECT RibbonIndex, MAX(IsReverse) FROM Tracks WHERE MediaName LIKE ? AND "
                               "RibbonConfiguration=0 GROUP BY RibbonIndex ORDER BY RibbonIndex", (track,)).fetchall()
        finally:
            src.close()
    except sqlite3.Error as e:
        print(f"no layouts from FM4's database: {e}")
        return []
    return [(int(r), 1 if rev else 0) for r, rev in rows if r is not None and 0 <= int(r) < 100]


def fm4_source_ribbons(fm4_db, track):
    """{FM4 ribbon: the ribbon whose world (collision, scenery) it races on} from FM4's Tracks
    ReverseIndex: the ribbon itself, a reverse layout's forward one. {} without the database."""
    if not fm4_db:
        return {}
    try:
        src = sqlite3.connect(f"file:{fm4_db}?mode=ro", uri=True)
        try:
            rows = src.execute("SELECT RibbonIndex, MIN(ReverseIndex) FROM Tracks WHERE MediaName LIKE ? "
                               "GROUP BY RibbonIndex", (track,)).fetchall()
        finally:
            src.close()
    except sqlite3.Error as e:
        print(f"no source ribbons from FM4's database: {e}")
        return {}
    return {int(r): int(s) for r, s in rows if r is not None and s is not None and 0 <= int(s) < 100}


def layout_geo(ai_dir, track, ribbon):
    """FM4's AI line of layout `ribbon`: <track>_NN.geo, or <track>_NN_R.geo for a reverse
    layout (any case), or None."""
    want = (f"{track.lower()}_{ribbon:02d}.geo", f"{track.lower()}_{ribbon:02d}_r.geo")
    try:
        names = os.listdir(ai_dir)
    except OSError:
        return None
    found = {n.lower(): n for n in names}
    return next((os.path.join(ai_dir, found[w]) for w in want if w in found), None)


def ai_lines(ai_dir, track, ribbon):
    """(the AI line of the circuit's layout, its other layouts' lines) in FM4's Media/AI/Tracks:
    <track>_NN.geo, any case; without the layout's own, the track's first (tools/fm4_timing.py)."""
    name = re.compile(re.escape(track.lower()) + r"_\d\d\.geo")
    geos = {n.lower(): os.path.join(ai_dir, n) for n in os.listdir(ai_dir) if name.fullmatch(n.lower())}
    if not geos:
        return None, []
    own = geos.get(f"{track.lower()}_{ribbon:02d}.geo") or geos[min(geos)]
    return own, [p for _, p in sorted(geos.items()) if p != own]


def _into(base, rel):
    """base/rel, through the folders that are there whatever their case (FM4's Ribbon_00, not a
    ribbon_00 beside it on a file system that tells them apart)."""
    path = base
    for part in rel.split("/"):
        try:
            part = next((n for n in os.listdir(path) if n.lower() == part.lower()), part)
        except OSError:
            pass
        path = os.path.join(path, part)
    return path


def add_routes(out, track, ribbon, ai_dir, fh1_disc, layouts=None, written=None):
    """The circuit's road network (<track>.nav, with Colorado's two small headers beside it as
    the circuit's) and its race route, from the AI line of the circuit's layout
    (tools/fm4_routes.py; its other layouts' own roads are left out, see there), and the
    map profiles that draw that road in its driven colour (media/ui, fm4_routes.map_profiles).
    All of them or none, and never an error: the step is optional, so whatever goes wrong in
    it (no AI line, a line or a network that is not what it should be, a build without
    tools/fm4_routes.py, a disk that fills) the circuit keeps the files it had and the import
    goes on. The files are written to a folder beside the mod's and moved in once every one
    of them is there; a move that fails takes the ones before it out again.
    layouts: {FH1 ribbon: AI line} of more lap layouts to race ("all layouts", #1127): their
    roads join the network and each gets its route in its own ribbon's folders
    (fm4_routes.build); when the network with them would not load, it is made without them.
    written: a dict that gets {FH1 ribbon: lap length in metres} of the layouts whose route was
    written. Returns the lap's length in metres when a race route was written."""
    key = track.lower()
    colorado = os.path.join(fh1_disc, "media", "tracks", "colorado")
    media = os.path.join(out, "media")
    stage, placed, made = None, [], []
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import fm4_routes
        geo, _ = ai_lines(ai_dir, track, ribbon)
        if geo is None:
            print(f"no road network: FM4 has no AI line for {track}")
            return None
        nav = os.path.join(colorado, "colorado.nav")
        files = None
        if layouts:
            try:
                files = fm4_routes.build(track, geo, nav, layouts=layouts)
            except ValueError as e:
                print(f"the other layouts' roads left out: {e}")
        if files is None:
            files = fm4_routes.build(track, geo, nav)
        lengths = {}
        for n, g in (layouts or {}).items():
            if f"aiopenworld/{key}/ribbon_{n:02d}/route_{fm4_routes.RACE_ROUTE:03d}.owt" in files:
                lengths[n] = fm4_routes.length(fm4_routes.ai_line(g))
        with open(os.path.join(colorado, "colorado.oww"), "rb") as f:
            files[f"tracks/{key}/{key}.oww"] = f.read()
        # FH1's two map profiles with the roads in their driven colour (a road not driven yet
        # is a grey the minimap loses on a circuit's tarmac): files of the circuit's mod
        files.update(fm4_routes.map_profiles(_into(os.path.join(fh1_disc, "media"), "ui")))
        main_owt = f"aiopenworld/{key}/ribbon_00/route_{fm4_routes.RACE_ROUTE:03d}.owt"
        lap = fm4_routes.length(fm4_routes.ai_line(geo)) if main_owt in files else None
        net = fm4_routes.read_nav(files[f"tracks/{key}/{key}.nav"])
        stage = tempfile.mkdtemp(prefix="fm4routes-", dir=os.path.dirname(os.path.abspath(out)))
        staged = []
        for n, (rel, data) in enumerate(files.items()):
            src = os.path.join(stage, str(n))
            with open(src, "wb") as f:
                f.write(data)
            staged.append((src, rel))
        for src, rel in staged:
            dst = _into(media, rel)
            missing, folder = [], os.path.dirname(dst)
            while not os.path.isdir(folder):
                missing.append(folder)
                folder = os.path.dirname(folder)
            for folder in reversed(missing):
                os.mkdir(folder)
                made.append(folder)
            os.replace(src, dst)
            placed.append(dst)
    except Exception as e:  # the step is optional: no error of its own may stop the import
        for path, undo in [(p, os.remove) for p in placed] + [(p, os.rmdir) for p in reversed(made)]:
            try:
                undo(path)
            except OSError:
                pass
        known = isinstance(e, (ImportError, OSError, ValueError))
        print(f"no road network: {e}" if known else f"no road network: {type(e).__name__}: {e}")
        return None
    finally:
        if stage:
            shutil.rmtree(stage, ignore_errors=True)
    print(f"road network: {len(net['nodes'])} nodes, {len(net['ways']) - 1} roads"
          + (f"; race route {fm4_routes.RACE_ROUTE}: {lap:.0f} m" if lap else "; no race route (not a lap)"))
    for n, m in sorted(lengths.items()):
        print(f"layout {n}: race route {fm4_routes.RACE_ROUTE} in ribbon {n}: {m:.0f} m")
    if written is not None:
        written.update(lengths)
    return lap


def ribbon_as_zero(root, track, layout):
    """A circuit with no Ribbon_00 (Le Mans: 01 and 02): FH1 crashed loading its free roam
    on ribbon 1 (in the collision manager, right after the collision index). The layout's
    ribbon becomes ribbon 0: Ribbon_NN to Ribbon_00, its files' _NN to _00, the PVS's ribbon
    field to 0, <track>_ribbonNN.sh to ribbon00. Gives the layout to use (0 if moved)."""
    names = {d.lower(): d for d in os.listdir(root)}
    if "ribbon_00" in names:
        return layout
    nums = sorted(int(d[7:]) for d in names if d.startswith("ribbon_") and d[7:].isdigit())
    if not nums:
        return layout
    n = layout if layout in nums else nums[0]
    src = os.path.join(root, names[f"ribbon_{n:02d}"])
    dst = os.path.join(root, "Ribbon_00")
    os.rename(src, dst)
    for name in os.listdir(dst):
        new = name.replace(f"_{n:02d}.", "_00.")
        if new != name:
            os.rename(os.path.join(dst, name), os.path.join(dst, new))
        if new.lower().endswith(".pvs"):
            p = os.path.join(dst, new)
            d = bytearray(open(p, "rb").read())
            struct.pack_into(">H", d, 16, 0)  # FPVS, version, header (8 bytes), ribbon u16
            open(p, "wb").write(d)
    for name in list(os.listdir(root)):
        if name.lower() == f"{track.lower()}_ribbon{n:02d}.sh":
            os.rename(os.path.join(root, name), os.path.join(root, name[:-5] + "00.sh"))
    print(f"Ribbon_{n:02d} moved to Ribbon_00 (the circuit has no ribbon 0)")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("track_dir")
    ap.add_argument("update_zip")
    ap.add_argument("out")
    ap.add_argument("--fm4-db")
    ap.add_argument("--circuit", action="store_true")
    ap.add_argument("--layout", type=int, default=0)
    ap.add_argument("--fh1-disc")
    ap.add_argument("--loose")
    ap.add_argument("--fm4-ai")
    ap.add_argument("--all-layouts", action="store_true")
    a = ap.parse_args()
    if a.fm4_ai and (not a.fh1_disc or not a.circuit):
        # the route's files go in ribbon_00, the ribbon --circuit makes the circuit's world
        # (ribbon_as_zero), and the network's tag tables come from the FH1 disc
        ap.error("--fm4-ai needs --fh1-disc and --circuit")
    track = os.path.basename(os.path.normpath(a.track_dir))
    lower = track.lower()
    if os.path.exists(a.out):
        shutil.rmtree(a.out)
    root = os.path.join(a.out, "media", "tracks", lower)
    tmp = tempfile.mkdtemp(prefix="fm4track-")
    try:
        files = 0
        for dirpath, _, names in os.walk(a.track_dir):
            rel = os.path.relpath(dirpath, a.track_dir)
            for n in names:
                if rel == "." and n.lower() == "bin.zip":
                    continue
                dst = os.path.normpath(os.path.join(root, rel, n))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(os.path.join(dirpath, n), dst)
                files += 1
        print(f"{files} loose files")
        layout = a.layout
        if a.circuit:
            layout = ribbon_as_zero(root, track, layout)
        bz = os.path.join(a.track_dir, "bin.zip")
        zf = zipfile.ZipFile(bz)
        members = 0
        with open(bz, "rb") as fh:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                dst = os.path.join(root, "bin", *info.filename.replace("\\", "/").split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(member_data(bz, zf, info, fh, tmp))
                members += 1
        print(f"{members} bin.zip members")
        out_db = os.path.join(a.out, "media", "db", "gamedb.slt")
        env_id = write_db(a.update_zip, out_db, track, a.fm4_db, tmp)
        if a.fh1_disc:
            add_stand_ins(root, track, a.fh1_disc, a.loose)
        lap = None
        main_ribbon = fm4_ribbon(a.track_dir, a.layout)
        reverse = dict(fm4_layouts(a.fm4_db, track))
        layouts = {}   # FH1 ribbon (FM4's: only the main layout moves, to 0): its AI line
        if a.all_layouts and a.circuit and a.fh1_disc and a.fm4_ai:
            have = {d.lower() for d in os.listdir(root)}
            for n in sorted(reverse):
                geo = layout_geo(a.fm4_ai, track, n)
                if n == main_ribbon:
                    continue
                if n == 0:  # FH1's ribbon 0 is the main layout's, whatever its FM4 ribbon is
                    print("layout 0: its world is the main layout's: left out")
                    continue
                if f"ribbon_{n:02d}" not in have or geo is None:
                    print(f"layout {n}: no Ribbon_{n:02d} or AI line: left out")
                    continue
                layouts[n] = geo
        written = {}
        if a.fh1_disc and a.fm4_ai:
            lap = add_routes(a.out, track, main_ribbon, a.fm4_ai, a.fh1_disc, layouts, written)
        if a.circuit:
            gamemodes = os.path.join(a.out, "media", "gamemodes", lower)
            if a.fh1_disc:
                copy_gamemodes(a.fh1_disc, a.update_zip, gamemodes, tmp)
            db = sqlite3.connect(out_db)
            try:
                rows = add_circuit_rows(db, lower, track, env_id, layout,
                                        lap if lap and a.fh1_disc else None,
                                        ribbon=main_ribbon)
                extra = {}
                if rows["race_row"]:
                    import circuit_ids
                    sources = fm4_source_ribbons(a.fm4_db, track)
                    have = {d.lower() for d in os.listdir(root)}
                    for n, length in sorted(written.items()):
                        world = sources.get(n, n)
                        if world != main_ribbon and f"ribbon_{world:02d}" not in have:
                            world = n
                        if world == main_ribbon:
                            world = 0  # the main layout's world is FH1's ribbon 0
                        try:
                            extra[n] = add_layout_row(db, lower, track, env_id, n, length,
                                                      source_ribbon=world)
                        except (circuit_ids.UnknownCircuit, ValueError) as e:
                            print(f"layout {n}: no race row: {e}")
                db.commit()
            finally:
                db.close()
            if rows["race_row"]:
                try:
                    write_countdown(gamemodes, rows["race_dev"])
                except (OSError, SystemExit) as e:  # no countdown: no race row either
                    print(f"no race: {e}")
                    db = sqlite3.connect(out_db)
                    for rid in [rows["race_row"]] + [r["race_row"] for r in extra.values()]:
                        db.execute("DELETE FROM Tracks WHERE id=?", (rid,))
                    db.commit()
                    db.close()
                    rows.update(race_row=0, race_dev="")
                    extra = {}
            for n, r in list(extra.items()):
                try:
                    write_countdown(gamemodes, r["race_dev"])
                except (OSError, SystemExit) as e:  # no countdown: no race on that layout
                    print(f"layout {n}: no race: {e}")
                    db = sqlite3.connect(out_db)
                    db.execute("DELETE FROM Tracks WHERE id=?", (r["race_row"],))
                    db.commit()
                    db.close()
                    del extra[n]
            import circuit_ids
            fields = {
                "key": lower, "source": circuit_ids.source_of(lower), "track": lower, "environment": env_id,
                "layout": layout, "ribbon": main_ribbon,
                "free_row": rows["free_row"], "race_row": rows["race_row"],
                "race_dev": rows["race_dev"]}
            if rows["race_row"]:
                # every layout to race, the main one first (#1127): race.<FM4 ribbon>
                fields[f"race.{main_ribbon:02d}"] = layout_line(rows["race_row"], lap, reverse.get(main_ribbon, 0))
                for n, r in sorted(extra.items()):
                    fields[f"race.{n:02d}"] = layout_line(r["race_row"], written[n], reverse.get(n, 0))
            write_circuit_txt(os.path.join(a.out, "circuit.txt"), fields)
        with open(os.path.join(a.out, "mod.toml"), "w") as f:
            f.write(f'name = "FM4 {track} (from your own FM4 disc)"\n'
                    'description = "Made by tools/fm4_track_mod.py. Never share it."\n')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
