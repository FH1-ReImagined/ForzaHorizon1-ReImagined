"""#1092: a bounded exhaustive walk over the launcher and the game both editing graphics-settings.json.

From a few starting points, every sequence of the events below up to a fixed depth is run (states that are the
same are walked once), and after each step the invariants of ingame.py are checked:

1. the launcher writes only into the file as it last looked at it (checked at every replace of the file);
2. every row it writes holds its own value of that row;
5. what the launcher shows is what a start runs, with Play and with the game's exe started alone: for every
   setting the start model below gives the value of Play without the file, or the row is held (the start does
   not apply the file's value here, and the row says so), or a change still waits for the file and the status
   line says so. One known difference is exempt: with Direct3D 12 and FSR 3 on, Play starts on Vulkan, which the
   exe alone can't (it is held to forza.toml's render values then);
6. no change is dropped without a word: the latest change of each setting (a launcher change, a Save) is what
   the launcher shows, or the Save's row is held with its note, or the launcher's change still waits with the
   warning showing;
7. no setting changes unless the player changed it: a look at the file changes a launcher setting only when a row
   that setting comes from holds another value than when the launcher last looked at it or wrote it (a Save of
   one row changes no other setting; the output settings come from the pair too, which the screen stores with
   Output; a fallback or a row two settings make, written by the launcher, never becomes the player's setting,
   also after a move to a copy of the file as the launcher last saw it). The baseline leaves out the rows the
   walk's own start model does not apply (held), not the record's held rows.

8. the status line after a look tells the truth about a waiting change: each setting it calls written holds the
   player's own latest launcher value, in the launcher and in the file's row for it, and each it calls replaced was
   changed by the player in the launcher and no longer holds that value.

One model input comes from the launcher itself: which rows it holds as its own settings give them (ingame.rows_of,
in World.remember), for the ledger's "a Save back to the launcher's own fallback value is no change".

The start model (graphics_menu_save.h on main): the file's rows replace forza.toml's values, a value on the command
line wins, and Output, Upscaling, MSAA scene resolution and Anti-aliasing go through game_start_render unless the
command line sets one of the render settings (RenderStartFlags' "set for this start").

FORZA_WALK_DEPTH sets the depth (default: the CI depth below); FORZA_WALK_EVENTS=all walks every event at it.
"""
import copy
import hashlib
import json
import zlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import antialiasing, config as config_mod, display, game, ingame, schema
from forza_launcher.config import Config, flatten, parse_toml, render_toml
from test_ingame_record import game_start_render

_real_read = ingame._read_pending


def _read(path):
    """The walk's own reads: never a failure it injects."""
    return _real_read(Path(path))


def read_rows(path):
    """The file's rows as the game's start reads them ({} when missing or damaged)."""
    try:
        raw, _stamp = _read(path)
        document = json.loads(raw.decode("utf-8"))
        if not isinstance(document, dict):
            return {}
        rows = document["settings"] if document.get("version") == 1 else {}
        return dict(rows) if isinstance(rows, dict) else {}
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return {}

# The settings a start runs that the rows decide (the start model's keys): the rows the walk's events change, and
# those the preset and Reset change too (ambient occlusion, lighting, the base FOVs).
RUN_KEYS = ("world_car_detail", "frame_rate", "world_shadow_filter", "vsync", "world_ambient_occlusion",
            "world_lighting", *sorted(schema.CAMERA_FOV_KEYS), "resolution", "resolution_scale",
            "fh1_upscaler", "present_effect", "fh1_output_width", "fh1_output_height", "fh1_native_scene_scale",
            "swap_post_effect", "fh1_scene_720p_native_hud")
RENDER_RUN = ("resolution", "resolution_scale", "fh1_upscaler", "present_effect", "fh1_output_width",
              "fh1_output_height", "fh1_native_scene_scale", "swap_post_effect", "fh1_scene_720p_native_hud")
DEFAULT_RUN = {"resolution": "", "resolution_scale": "1", "fh1_upscaler": "off", "present_effect": "bilinear",
               "fh1_output_width": "2560", "fh1_output_height": "1440", "fh1_native_scene_scale": "1",
               "swap_post_effect": "none", "fh1_scene_720p_native_hud": "false"}
# The launcher settings the ledger follows (what the launcher shows for the walk's rows).
RENDER_KEYS = ("resolution", "resolution_scale", "forza_antialiasing", "present_effect", "fsr3_output_resolution")
TRACKED = ("world_car_detail", "frame_rate", "world_shadow_filter", "resolution", "resolution_scale",
           "forza_antialiasing", "present_effect", "fsr3_output_resolution",
           *(("gpu_backend",) if "gpu_backend" in schema.BY_KEY else ()))
# The file rows each launcher setting a look may change comes from (invariant 7): the pair sets the Anti-aliasing and
# the FSR 3 settings, and Render scale too when a Save picks SMAA (it runs at the output's own scale).
# A Save of the pair stores Output with it, and the next start runs the new mode at that Output: the output settings
# come from the pair too.
ROWS_OF = {**{k: ("output", "upscaler", "anti_aliasing") for k in
              ("resolution", "fsr3_output_resolution", "fh1_output_resolution")},
           "resolution_scale": ("resolution_scale", "upscaler", "anti_aliasing"),
           **{k: ("upscaler", "anti_aliasing") for k in ingame.PAIR_SOURCES}}
SEVEN = (*TRACKED, "fsr3_mode", *(("fh1_upscaler", "fh1_output_resolution") if "fh1_upscaler" in schema.BY_KEY
                                  else ()))
VALID_AT_START = {"world_car_detail": ("console", "high", "ultra"), "world_shadow_filter": ("console", "soft", "softer"),
                  "vsync": ("true", "false"), "world_ambient_occlusion": ("off", "low", "high"),
                  "world_lighting": ("console", "realistic"),
                  **{k: ("0", *map(str, range(40, 91))) for k in schema.CAMERA_FOV_KEYS}}
# The file row each followed launcher setting is in (the render rows go as one).
ROW_OF = {"resolution": "output", "resolution_scale": "resolution_scale", "forza_antialiasing": "anti_aliasing",
          "present_effect": "upscaler", "fsr3_output_resolution": "output"}
RENDER_VALUES = {"output": ("720p", "1080p", "1440p", "4k"), "resolution_scale": ("1", "2", "3"),
                 "upscaler": ("off", "quality", "balanced", "dlss", "fsr3_quality", "fsr3_balanced",
                              "fsr3_performance", "fsr1_quality", "fsr1_balanced", "fsr1_performance"),
                 "anti_aliasing": ("game", "integrated", "smaa", "dlaa", "fsr3_native")}


def _text(value):
    return str(value).lower() if isinstance(value, bool) else str(value)


def valid_at_start(key, value):
    """graphics_menu_save.h ValidAtStart for the walk's rows."""
    if key == "frame_rate":
        return value.isdigit() and not value.startswith("0") and (int(value) in (20, 30, 40) or 60 <= int(value) <= 240)
    return value in VALID_AT_START.get(key, ())


def same_run(a, b, key):
    """Two values of a start's setting that run the same: Resolution preset Default is 1280 x 720."""
    if key == "resolution":
        return (a or "720p") == (b or "720p")
    return a == b


def start_run(toml_text, argv, rows):
    """What a start runs: forza.toml, the command line over it, the file's rows over forza.toml (not over the
    command line), and the render rows as one group (game_start_render) unless the command line sets one of the
    render settings."""
    run = {k: _text(v) for k, v in flatten(parse_toml(toml_text)).items()}
    line = {}
    for arg in argv:
        if str(arg).startswith("--") and "=" in str(arg):
            key, value = str(arg)[2:].split("=", 1)
            line[key] = value
    run.update(line)
    for key, value in rows.items():
        if key not in ingame.RENDER and isinstance(value, str) and valid_at_start(key, value) and key not in line:
            run[key] = value
    render = {k: v for k, v in rows.items() if k in ingame.RENDER and isinstance(v, str) and v in RENDER_VALUES[k]}
    if not set(line) & set(RENDER_RUN):
        run.update(game_start_render(render, run) or {})
    return run


def copy_config(cfg):
    """A copy of a Config: launcher.json's dict by JSON (fast), every other attribute as deepcopy has it."""
    new = object.__new__(type(cfg))
    for key, value in cfg.__dict__.items():
        if key == "d":
            new.__dict__[key] = json.loads(json.dumps(value))
        elif callable(value) or isinstance(value, (str, int, float, bool, bytes, type(None), Path)):
            new.__dict__[key] = value
        else:
            new.__dict__[key] = copy.deepcopy(value)
    return new


class World:
    """One launcher (its launcher.json, the window's steps as functions), its data folder's file, the game."""

    def __init__(self, root):
        self.root = root
        self.a, self.b = root / "A", root / "B"
        self.a.mkdir()
        self.b.mkdir()
        self.path = root / "launcher.json"
        self.install = game.GameInstall(root / "rt", root / "rt" / game.EXE)
        (root / "rt").mkdir()
        self.session = "play"
        self.locked = False
        self.armed = ""
        self.ledger = {}
        self.waiting_file = {}
        self.seen = {}
        self.tick = 0
        self.problems = []
        self.cfg = None
        self.writing = None
        self.looking = False
        self.injected = False     # a failure was injected in this step
        self.free_look = False    # this step's last look found the file free, and nothing failed after it
        # The file's rows as the launcher last looked at or wrote them, whichever data folder (None: it never did),
        # and row -> (value, the launcher's settings) for the rows it holds as its settings give them (7).
        self.known = None
        self.wrote = {}
        self.look_read = False
        self.unlooked = False     # the file was deleted by hand since the launcher's last look
        self.player = {}          # setting -> the player's latest launcher value of it (invariant 8)
        self.called = set()       # ("written" or "replaced", setting) of every line invariant 8 checked
        self.observed = {}        # the file as a refused write of the launcher read it back since its last look
        self.known_all = None
        self.rewritten = set()    # settings whose change waited when the file was damaged or deleted (rule 6's window)

    # --- the file -------------------------------------------------------------------------------------------
    def file(self, folder=None):
        return (folder or Path(self.cfg.data_home())) / ingame.FILENAME

    def rows(self):
        return read_rows(self.file())

    def stamp(self, folder=None):
        try:
            return _read(self.file(folder))[1]
        except OSError:
            return None

    def write_file(self, data: bytes, folder=None):
        path = self.file(folder)
        path.write_bytes(data)
        self.tick += 1
        ns = 1_800_000_000_000_000_000 + self.tick * 1_000_000_000
        os.utime(path, ns=(ns, ns))

    # --- the launcher ---------------------------------------------------------------------------------------
    def load(self):
        self.cfg = Config(self.path)
        self.cfg.on_graphics_warning = lambda message: None
        self.cfg.on_graphics_taken_in = lambda _keys, notes=(): [self.said(text) for text, _error in notes]
        self.said(self.cfg.ingame_import_notice)   # the window shows the start's look in its status line
        return self.cfg

    def look(self):
        """The window's look at the file (game exit, before a change on the page, Play): its lines go to the
        status line."""
        ingame.import_pending(self.cfg, self.said, lambda _m: None)

    def said(self, text):
        """A line of the status line: a waiting change written over Saves away and back (the known window) is said
        when it names that row."""
        for key, (kind, value, row) in list(self.ledger.items()):
            if kind == "G~" and "it is written now" in text and ingame._row_label(row[0]) in text:
                self.ledger[key] = ("G~!", value, row)
                self.called.add(("over a file written anew" if row[2:] else "over Saves away and back", key))

    def tracked(self):
        return {k: self.cfg.settings.get(k) for k in TRACKED}

    def remember(self, rows, cfg=None):
        """The launcher knows its data folder's file as `rows` (its look read it, or it wrote them): invariant 7's
        baseline, and the rows it holds as its own settings give them (with those settings, for a Save of the
        same value: Play's fallback is not the player's choice)."""
        cfg = cfg or self.cfg
        # held: the rows the walk's own start model does not apply (the exe alone with forza.toml's values)
        run = start_run(render_toml(cfg), [], {})
        render = {k: v for k, v in rows.items() if k in ingame.RENDER and isinstance(v, str) and v in RENDER_VALUES[k]}
        render_held = bool(render) and game_start_render(render, run) is None
        held = {k for k, v in rows.items() if k in ingame.ROWS and (
            (k in ingame.RENDER and render_held) or (k not in ingame.RENDER and not valid_at_start(k, str(v))))}
        self.known = {k: v for k, v in rows.items() if k in ingame.ROWS and k not in held}
        self.known_all = {k: v for k, v in rows.items() if k in ingame.ROWS}   # (held ones too: for "written anew")
        self.observed = {}
        wanted = ingame.rows_of(cfg)
        snap = {k: cfg.settings.get(k) for k in SEVEN}
        wrote = dict(self.wrote)
        for row in ingame.ROWS:
            value = rows.get(row)
            if value is not None and wanted.get(row) == value and row not in held:
                wrote[row] = (value, snap)
            elif row in wrote and value is not None and wrote[row][0] != value:
                del wrote[row]
        self.wrote = wrote

    def all_settings(self):
        return {k: self.cfg.settings.get(k) for k in (*ingame.LAUNCHER_ROWS, *ingame.RENDER_SOURCES)}

    def player_changed(self, before):
        """The player's own latest launcher value of each setting a launcher change moved (invariant 8)."""
        for key, value in self.all_settings().items():
            if before.get(key) != value:
                self.player[key] = value

    def launcher(self, change):
        """A launcher change as the page makes it: the look first, then the change, then the save."""
        self.look()
        before = self.tracked()
        before_all = self.all_settings()
        change(self.cfg)
        after = self.tracked()
        moved = [key for key in TRACKED if after[key] != before[key]]
        self.player_changed(before_all)
        if set(moved) & set(RENDER_KEYS):   # the render rows go as one: the launcher's change of one is of them all
            moved = sorted(set(moved) | set(RENDER_KEYS))
        for key in moved:
            self.ledger[key] = ("L", after[key], None)
        if self.armed == "between":
            # a Save between the page's look and its save (within the page's save delay)
            self.armed = ""
            self.injected = True
            self.save_car()
        self.cfg.save()
        self.note_file_values()

    def save_car(self):
        value = "high" if self.rows().get("world_car_detail") == "ultra" else "ultra"
        self.game_save({"world_car_detail": value})

    def note_file_values(self):
        """For each launcher change still waiting, the file's value it has to replace (the known window: two Saves
        that change that row away and back to it look like no Save to the launcher)."""
        rows = self.rows()
        for key, (kind, value, row) in list(self.ledger.items()):
            if kind == "L" and row is None:
                self.ledger[key] = ("L", value, ("file", self.file_value(key, rows)))
                self.waiting_file[key] = (value, self.file_value(key, rows))
                self.rewritten.discard(key)

    def file_lost(self):
        """The file is damaged or deleted now: the launcher changes that wait for it, still in their known window."""
        waiting = ingame.waiting(self.cfg)
        self.rewritten |= {key for key, (value, _held) in self.waiting_file.items()
                           if ROW_OF.get(key, key) in waiting and self.cfg.settings.get(key) == value}

    def shows(self):
        """What the game's screen shows in this session: what its start runs (Play's or the exe's)."""
        try:
            run = self.run(self.session == "play")
        except RuntimeError:
            run = self.run(False)
        mode = run.get("fh1_upscaler", "off")
        return {"world_car_detail": run.get("world_car_detail"), "frame_rate": run.get("frame_rate"),
                "resolution_scale": run.get("resolution_scale"), "output": run.get("resolution") or "720p",
                "anti_aliasing": (mode if mode in ("smaa", "fsr3_native") else
                                  "integrated" if mode.startswith("fsr3_") else "game")}

    def game_save(self, rows, changed_only=True):
        """A Save on the game's Graphics screen: the rows changed there (ChangedRows: a value the screen already
        shows is not stored; the pair and Output together, as WithPairedRows stores them) merged into the file as
        it is now."""
        if changed_only:
            shown = self.shows()
            if all(shown.get(k) == v for k, v in rows.items() if k in shown and k not in ("upscaler", "output")):
                return   # nothing changed on the screen: a Save stores nothing
        old = read_rows(self.file())
        current = {**old, **rows}
        self.write_file(json.dumps({"version": 1, "settings": current}).encode())
        wrote = self.wrote
        # The launcher will see this file as written anew when it lacks a row the launcher last saw (a Save into a
        # damaged or deleted file): then every row of it is that Save's.
        anew = self.known is not None and any(row not in current for row in (self.known_all or self.known))

        def unchanged(row):   # the launcher will see no change of this row (as it last saw the file)
            return not anew and self.known is not None and self.known.get(row) == current.get(row)
        pair = ("upscaler", "anti_aliasing")
        # The pair as the launcher wrote it for its own settings (Play's fallback), while they are still the ones it
        # wrote it for: no Save of the player's.
        own_pair = all(row in wrote and wrote[row][0] == current.get(row) and
                       all(wrote[row][1].get(k) == self.cfg.settings.get(k) for k in
                           ("present_effect", "fsr3_mode", "forza_antialiasing", "resolution", "fh1_upscaler"))
                       for row in pair)
        # (a pair no start on Vulkan applies, ReGPU's FSR 1, is held: it brings no Output along)
        pair_held = str(rows.get("upscaler") or "").startswith("fsr1_")
        pair_news = any(row in rows and not unchanged(row) for row in pair) and not own_pair and not pair_held
        if "output" in rows and not pair_news and unchanged("output"):
            # Output as the launcher last saw it, with a pair that brings none (held, or the launcher's own): an
            # earlier Save's pair that brought it, not looked at yet, is gone from the file, and so is its Output
            for key in ("resolution", "fsr3_output_resolution"):
                if self.ledger.get(key, (None, None, None))[0] == "G" and self.ledger[key][2] == "output":
                    self.ledger[key] = ("G", self.cfg.settings.get(key), "output")
        for row, value in rows.items():
            with_pair = row == "output" and pair_news   # stored with a changed pair: the next start runs it
            if old.get(row) == value and not with_pair:
                continue   # the screen stored it again with the pair: the file's row did not change
            for key, setting in self.saved_settings(row, value, rows).items():
                if row in pair and own_pair:
                    self.ledger[key] = ("G", self.cfg.settings.get(key), row)   # the launcher's fallback stays
                    continue
                if not with_pair and row in wrote and wrote[row][0] == value and unchanged(row) and \
                        wrote[row][1].get(key) != setting:
                    # back to the value the launcher wrote there for another setting of its own (Play's fallback,
                    # ...) since its last look: no change to the launcher, the setting stays as it is
                    self.ledger[key] = ("G", self.cfg.settings.get(key), row)
                    continue
                wait = self.waiting_file.get(key)
                if wait and wait[1] == self.file_value(key, current) and self.file_value(key, old) is not None and \
                        self.file_value(key, old) != wait[1] and self.cfg.settings.get(key) == wait[0]:
                    # away and back to the value the file had when the launcher's change was made: the known window
                    self.ledger[key] = ("G~", setting, (row, wait[0]))
                    continue
                self.ledger[key] = ("G", setting, row)
        # The file was damaged or deleted while a launcher change waited, and the game's Saves since hold every row the
        # launcher knew again: it can't tell this file from the one the change was made against, so a Save of the value
        # that file had looks like none (the known window's other form). While a known row is missing it can.
        self.rewritten &= {key for key in self.rewritten if ROW_OF.get(key, key) in ingame.waiting(self.cfg)}
        for key in self.rewritten if not anew else ():
            kind, setting, row = self.ledger.get(key, (None, None, None))
            value, held = self.waiting_file[key]
            if kind == "G" and held is not None and self.file_value(key, current) == held and \
                    self.cfg.settings.get(key) == value != setting:
                self.ledger[key] = ("G~", setting, (row, value, "anew"))
        # (the other render rows of the file are not this Save's: what the launcher holds for them stands)
        if "anti_aliasing" in rows and self.ledger.get("resolution_scale", (None, None, None))[2] == "anti_aliasing":
            del self.ledger["resolution_scale"]   # the scale an earlier Save of SMAA ran at: this pair replaces it
        if rows.get("anti_aliasing") == "smaa" and self.cfg.settings.get("resolution_scale") not in (1, 2, 3) and \
                "resolution_scale" not in current:
            # SMAA runs at the output's own scale: the Save's new Output, else the launcher's Resolution preset (an
            # Output the Save left as it was changes no setting)
            output = rows.get("output") if rows.get("output") is not None and (
                not unchanged("output") or pair_news) else self.cfg.settings.get("resolution")
            self.ledger["resolution_scale"] = ("G", int(ingame.SCALE_OF.get(output, "1")), "anti_aliasing")

    @staticmethod
    def file_value(key, rows):
        """The file's row for a launcher setting the walk follows."""
        return rows.get(ROW_OF.get(key, key))

    def saved_settings(self, row, value, rows):
        """The launcher settings a Save's row stands for (the ones the walk follows): Output the one it stands for
        after the Save (FSR 3 on: FSR 3's output; 720p: Resolution preset in every mode)."""
        if row == "world_car_detail":
            return {row: value}
        if row == "world_shadow_filter":
            return {row: value}
        if row == "frame_rate":
            return {row: int(value)}
        if row == "output":
            upscaler = rows.get("upscaler")
            if str(upscaler or "").startswith("fsr1_"):
                upscaler = None   # a held pair: Output stands for what the launcher's own mode gives
            fsr3 = upscaler.startswith("fsr3_") if upscaler else self.cfg.settings.get("present_effect") == "fsr3"
            return {"fsr3_output_resolution" if fsr3 and value != "720p" else "resolution": value}
        if row == "upscaler":
            if value.startswith("fsr1_"):
                return {}   # ReGPU's FSR 1: a start on Vulkan does not apply it, the launcher holds it
            if value.startswith("fsr3_"):
                return {"present_effect": "fsr3"}
            return {"present_effect": "bilinear"} if self.cfg.settings.get("present_effect") == "fsr3" else {}
        if row == "resolution_scale" and rows.get("anti_aliasing") not in ("smaa",):
            return {row: int(value)}
        if row == "anti_aliasing":
            return {"forza_antialiasing": "game" if value == "integrated" else value}
        return {}

    def screen_pair(self):
        """Output as the game's screen shows it in this session (the start's resolution)."""
        run = self.run(self.session == "play")
        output = run.get("resolution") or "720p"
        return output if output in RENDER_VALUES["output"] else None

    def run(self, play, with_file=True, plan=None):
        rows = self.rows() if with_file else {}
        if play:
            plan = plan or self.plan()
            return start_run(plan.toml_text, plan.argv, rows)
        return start_run(render_toml(self.cfg), [], rows)

    def plan(self):
        """Play's plan (it does not depend on the file: the import before it is a step of its own here)."""
        return game.build_plan(self.cfg, self.install, write=False, log=lambda _t: None, import_graphics=False)

    # --- snapshots --------------------------------------------------------------------------------------------
    def snapshot(self):
        files = {}
        for folder in (self.a, self.b):
            path = folder / ingame.FILENAME
            files[str(folder)] = (path.read_bytes(), path.stat().st_mtime_ns) if path.exists() else None
        cfg = copy_config(self.cfg)
        cfg.d = zlib.compress(json.dumps(cfg.d).encode())   # small while it waits in the frontier
        return (cfg, zlib.compress(self.path.read_bytes()) if self.path.exists() else None, files,
                (self.session, self.locked, self.armed, dict(self.ledger), dict(self.seen), self.tick,
                 dict(self.waiting_file), json.dumps([self.known, self.wrote, self.unlooked, self.observed, self.known_all,
                                                       self.player, sorted(self.rewritten)])))

    def restore(self, snap):
        cfg, launcher_json, files, (self.session, self.locked, self.armed, ledger, seen, self.tick, waiting,
                                    known) = snap
        self.waiting_file = dict(waiting)
        (self.known, self.wrote, self.unlooked, self.observed, self.known_all, self.player,
         rewritten) = json.loads(known)
        self.rewritten = set(rewritten)
        self.wrote = {r: tuple(v) for r, v in self.wrote.items()}
        packed, cfg.d = cfg.d, None
        self.cfg = copy_config(cfg)
        cfg.d = packed
        self.cfg.d = json.loads(zlib.decompress(packed))
        self.ledger, self.seen = dict(ledger), dict(seen)
        if launcher_json is None:
            self.path.unlink(missing_ok=True)
        else:
            self.path.write_bytes(zlib.decompress(launcher_json))
        for folder, data in files.items():
            path = Path(folder) / ingame.FILENAME
            if data is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(data[0])
                os.utime(path, ns=(data[1], data[1]))

    def key(self):
        """The state, for walking each one once: the files, launcher.json's settings and record (stamps as
        "the file's now" or not), and the walk's own state."""
        now = self.stamp()
        record = dict(self.cfg.d.get("graphics_rows") or {})
        for name in ("stamp",):
            record[name] = "now" if record.get(name) == now else str(record.get(name) is None)
        record.pop("folder", None)
        record["here"] = (self.cfg.d.get("graphics_rows") or {}).get("folder") == str(self.cfg.data_home())
        files = []
        for folder in (self.a, self.b):
            path = folder / ingame.FILENAME
            files.append(path.read_text(errors="replace") if path.exists() else None)
        return json.dumps([files, self.cfg.settings, record, self.cfg.advanced.get("data_root"),
                           self.cfg.d.get("last_graphics_import") == now, self.session, self.locked, self.armed,
                           sorted(self.ledger.items()), sorted(self.waiting_file.items()),
                           getattr(self.cfg, "_graphics_write_state", None) is not None,
                           {k: v == self.stamp(Path(k)) for k, v in self.seen.items()}, self.known, self.wrote,
                           self.unlooked, self.observed, self.known_all, self.player, sorted(self.rewritten)],
                          sort_keys=True, default=str)


class Walk:
    """The events and the checks, over a World."""

    def __init__(self, world, test):
        self.w, self.t = world, test

    # --- the events -------------------------------------------------------------------------------------------
    def events(self):
        w = self.w

        def toggle(key, a, b):
            def change(cfg):
                value = b if cfg.settings.get(key) == a else a
                if key == "forza_antialiasing" and antialiasing.refusal({**cfg.settings, key: value}):
                    return   # the page offers a separate method only on Vulkan at 16:9
                if key == "present_effect" and value == "fsr3" and cfg.settings.get("forza_antialiasing") != "game":
                    return   # (the Settings page sets Anti-aliasing to Game MSAA when FSR 3 is picked)
                cfg.settings[key] = value
            return lambda: w.launcher(change)

        def reset():
            w.look()
            before_all = w.all_settings()
            w.cfg.replace_settings({**schema.defaults(), **config_mod.FIRST_RUN,
                                    "swap_post_effect": "fxaa"})   # (the walk's post effect, kept)
            w.cfg.graphics_reset = True   # as MainWindow.reset_settings: every row is the newest change
            for key in TRACKED:   # Reset sets every setting: the newest change of each
                w.ledger[key] = ("L", w.cfg.settings.get(key), None)
            w.player_changed(before_all)
            w.cfg.save()
            w.note_file_values()

        def preset():
            w.launcher(lambda cfg: cfg.apply_preset("intel"))

        def recommended():
            w.launcher(lambda cfg: cfg.settings.update(frame_rate=40))   # a card's fix, as the banner applies it

        def backend():
            # Use Direct3D 12 / Use Vulkan (ui/pages.py): apply_external + flush, no look first.
            before = w.tracked()
            before_all = w.all_settings()
            if w.cfg.settings.get("gpu_backend", "vulkan") == "vulkan":
                w.cfg.settings["gpu_backend"] = "d3d12"
                w.cfg.settings.update(antialiasing.for_backend(w.cfg.settings))
            else:
                w.cfg.settings["gpu_backend"] = "vulkan"
            moved = [key for key in TRACKED if w.cfg.settings.get(key) != before[key]]
            w.player_changed(before_all)
            if set(moved) & set(RENDER_KEYS):   # the render rows go as one (the Graphics API is not one of them)
                moved = sorted(set(moved) | set(RENDER_KEYS))
            for key in moved:
                w.ledger[key] = ("L", w.cfg.settings.get(key), None)
            w.cfg.save()
            w.note_file_values()

        def other_page():
            w.cfg.d["check_updates"] = not w.cfg.d.get("check_updates")
            w.cfg.save()

        def play():
            w.cfg.save()   # the page's flush
            w.look()       # the window's own look (MainWindow._import_ingame_graphics), then the plan
            game.build_plan(w.cfg, w.install, write=True, log=lambda _t: None, import_graphics=False)
            w.session = "play"

        def exe():
            w.session = "exe"

        def other():
            return w.b if w.cfg.advanced.get("data_root") == str(w.a) else w.a

        def switch():
            here = w.cfg.advanced.get("data_root")
            w.cfg.advanced["data_root"] = str(other())
            w.cfg.save()
            w.look()
            w.cfg.advanced["data_root"] = here
            w.cfg.save()
            w.look()
            w.ledger.clear()   # another data folder's file is what runs there: the launcher takes it, and says so
            w.waiting_file.clear()
            w.rewritten.clear()

        def switch_copy():
            # Setup's data folder moved to a folder holding a copy of this one's file (same bytes and time)
            import shutil
            there = other()
            (there / ingame.FILENAME).unlink(missing_ok=True)
            if w.file().exists():
                shutil.copy2(w.file(), there / ingame.FILENAME)
            w.cfg.advanced["data_root"] = str(there)
            w.cfg.save()
            w.look()
            # (a copy holds what the launcher last saw: its values and a change still waiting stay, rule 7)

        def restart():
            w.load()
            w.look()   # the window's first look (load imported already; a second look is quiet)

        def update():
            # The update from main's launcher: it took the file in, deleted it and kept the rows it refused
            # (stamp saved as its last import), and its launcher.json has no record.
            w.look()
            w.write_file(json.dumps({"version": 1, "settings": {"world_shadow_filter": "ultra"}}).encode())
            data = json.loads(w.path.read_text())
            data.pop("graphics_rows", None)
            data["last_graphics_import"] = w.stamp()
            w.path.write_text(json.dumps(data))
            w.ledger = {k: v for k, v in w.ledger.items()
                        if not v[0].startswith("G") or w.cfg.settings.get(k) == v[1]}
            w.ledger["world_shadow_filter"] = ("G", "ultra", "world_shadow_filter")
            w.known, w.wrote, w.known_all = None, {}, None   # a launcher.json without the record: nothing known
            w.load()

        def save(rows):
            return lambda: w.game_save(rows)

        def save_pair(aa):
            def run():
                output = w.screen_pair()
                w.game_save({"upscaler": "off", "anti_aliasing": aa, **({"output": output} if output else {})})
            return run

        def save_fsr1():
            # a ReGPU session's Save of FSR 1 (the pair with Output): no start on Vulkan applies it, so it is held
            output = w.screen_pair()
            w.game_save({"upscaler": "fsr1_quality", "anti_aliasing": "integrated",
                         **({"output": output} if output else {})})

        def save_car():
            value = "high" if w.rows().get("world_car_detail") == "ultra" else "ultra"
            w.game_save({"world_car_detail": value})

        def lock():
            w.locked = not w.locked

        def arm(kind):
            def run():
                w.armed = kind
            return run

        def damage():
            w.file_lost()
            w.write_file(b"{\"version\": 1, \"settings\": {")
            w.ledger = {k: v for k, v in w.ledger.items()
                        if not v[0].startswith("G") or w.cfg.settings.get(k) == v[1]}

        def delete():
            # the file deleted by hand in the current data folder: the Saves it held go with it
            if w.file().exists():
                w.file_lost()
                w.file().unlink()
                w.tick += 1
                w.unlooked = True   # (the launcher has not looked since: the file as it is now is not known)
            w.ledger = {k: v for k, v in w.ledger.items()
                        if not v[0].startswith("G") or w.cfg.settings.get(k) == v[1]}

        return {
            "car": toggle("world_car_detail", "console", "ultra"), "fr90": toggle("frame_rate", 60, 90),
            "match": toggle("frame_rate", 60, 0), "scale": toggle("resolution_scale", 1, 4),
            "default": toggle("resolution", "1440p", ""), "smaa": toggle("forza_antialiasing", "game", "smaa"),
            "reset": reset, "preset": preset, "recommended": recommended,
            **({"backend": backend} if "gpu_backend" in schema.BY_KEY else {}),   # a setting on Windows only
            "other": other_page, "play": play, "exit": lambda: w.look(), "exe": exe, "switch": switch,
            "switch-copy": switch_copy,
            "restart": restart, "update": update,
            "g-car": save_car, "g-fr120": save({"frame_rate": "120"}), "g-fr60": save({"frame_rate": "60"}),
            "g-scale": save({"resolution_scale": "2"}), "g-output": save({"output": "1080p"}),
            "native": toggle("forza_antialiasing", "game", "fsr3_native"),
            "fsr3": toggle("present_effect", "bilinear", "fsr3"),
            "fsr3out": toggle("fsr3_output_resolution", "4k", "1440p"),
            **({"dlssout": toggle("fh1_output_resolution", "1440p", "4k")}
               if "fh1_output_resolution" in schema.BY_KEY else {}),
            "g-smaa": save_pair("smaa"), "g-game": save_pair("game"), "g-fsr1": save_fsr1,
            "lock": lock, "i-write": arm("write"), "i-replace": arm("replace"), "i-read": arm("read"),
            "i-between": arm("between"), "damage": damage, "delete": delete,
        }

    # --- the hooks: failures injected, invariants 1 and 2 at every write --------------------------------------
    def hooks(self):
        w = self
        world = self.w
        real_replace, real_read, real_write_rows = os.replace, ingame._read_pending, ingame.write_rows
        real_import, real_record_changes = ingame.import_pending, ingame.record_changes

        def replace(src, dst):
            if Path(dst).name == ingame.FILENAME:
                if world.armed == "replace":
                    world.armed = ""
                    world.injected = True
                    world.free_look = False
                    save_car_now()   # the game holds the file open while it Saves, then renames its Save in
                    # (the launcher reads the file back after the refusal: a row that differs from that at the next
                    # look is news too)
                    world.observed = {**read_rows(Path(dst)), **world.observed}
                    raise PermissionError(13, "in use by the game")
                if world.locked:
                    world.free_look = False
                    raise PermissionError(13, "locked")
                w.check_write(Path(dst), Path(src))
                real_replace(src, dst)
                world.seen[str(Path(dst).parent)] = world.stamp(Path(dst).parent)
                world.remember(read_rows(Path(dst)), world.writing or world.cfg)
                world.unlooked = False
                return
            real_replace(src, dst)

        def read(path):
            if Path(path).name == ingame.FILENAME and world.armed == "read":
                world.armed = ""
                world.injected = True
                world.free_look = False
                raise PermissionError(13, "read lock")
            try:
                out = real_read(path)
            except FileNotFoundError:
                if world.looking and Path(path).name == ingame.FILENAME:
                    world.looking = False
                    world.look_read = True
                    world.seen[str(Path(path).parent)] = None   # the look found no file
                raise
            if world.looking and Path(path).name == ingame.FILENAME:
                world.looking = False
                world.look_read = True
                world.seen[str(Path(path).parent)] = out[1]   # the import's look at the file
            return out

        def write_rows(cfg, updates, warn=None, expected=ingame.UNKNOWN):
            if world.armed == "write":
                world.armed = ""
                world.injected = True
                world.free_look = False
                save_car_now()   # a Save lands between the launcher's look and its write
            world.writing = cfg
            try:
                return real_write_rows(cfg, updates, warn, expected)
            finally:
                world.writing = None

        def import_pending(cfg, *args, **kwargs):
            folder = Path(cfg.data_home())
            before = {k: cfg.settings.get(k) for k in SEVEN}
            rows_then, known = read_rows(folder / ingame.FILENAME), (world.known, dict(world.observed),
                                                                     world.known_all)
            world.looking, world.look_read = True, False
            cfg._graphics_lines = {}
            try:
                return real_import(cfg, *args, **kwargs)
            finally:
                world.looking = False
                world.free_look = not world.locked and not world.injected
                w.check_seven(cfg, before, rows_then, known)
                w.check_eight(cfg)
                record = cfg.d.get("graphics_rows") or {}
                if record.get("folder") == str(folder) and record.get("stamp") == world.stamp(folder):
                    world.remember(read_rows(folder / ingame.FILENAME), cfg)   # (with what the look wrote)
                elif world.look_read:
                    world.remember(rows_then, cfg)   # what the look read (a Save landed while it wrote)
                if world.look_read:
                    world.unlooked = False

        def record_changes(cfg, *args, **kwargs):
            """A save that writes a waiting change says so too, as a look does."""
            if getattr(cfg, "_graphics_looking", False):
                return real_record_changes(cfg, *args, **kwargs)   # a look's own save: that look's lines stand
            cfg._graphics_lines = {}
            out = real_record_changes(cfg, *args, **kwargs)
            w.check_eight(cfg)
            return out

        def save_car_now():
            world.save_car()

        # plain functions, not mocks: a mock keeps every call, and the walk makes millions
        return [patch("os.replace", new=replace), patch.object(ingame, "_read_pending", new=read),
                patch.object(ingame, "write_rows", new=write_rows),
                patch.object(ingame, "import_pending", new=import_pending),
                patch.object(ingame, "record_changes", new=record_changes),
                patch.object(display, "screen_rates", new=lambda *_a, **_k: [60.0])]

    def problem(self, text):
        self.w.problems.append(text)

    def check_write(self, path, src):
        """Invariants 1 and 2, at the replace of the file."""
        w = self.w
        folder = str(path.parent)
        before = w.stamp(path.parent)
        if before != w.seen.get(folder, "unseen") and not (before is None and w.seen.get(folder) is None):
            self.problem(f"1: wrote over a file the launcher had not looked at ({folder[-1]})")
        old = read_rows(path)
        new = json.loads(src.read_text())["settings"]
        wanted = ingame.rows_of(w.writing or w.cfg)
        for key in set(old) | set(new):
            if key in ingame.ROWS and old.get(key) != new.get(key) and new.get(key) != wanted.get(key):
                self.problem(f"2: wrote {key}={new.get(key)!r}, the launcher has {wanted.get(key)!r}")

    def check_eight(self, cfg):
        """Invariant 8, at each look and save: what its status line calls written or replaced (the launcher's report of
        it). A setting called written decides a row of the file in the launcher's mode, and that row holds it."""
        lines = getattr(cfg, "_graphics_lines", None) or {}
        if not lines:
            return
        rows = read_rows(Path(cfg.data_home()) / ingame.FILENAME)
        self.w.called |= {(kind, key) for kind, keys in lines.items() for key in keys}
        for key, value in (lines.get("written") or {}).items():
            if key not in self.w.player or self.w.player[key] != value or cfg.settings.get(key) != value:
                self.problem(f"8: the line calls {key}={value!r} written, the player's is "
                             f"{self.w.player.get(key)!r} and the launcher shows {cfg.settings.get(key)!r}")
            row, held_value = self.decided(cfg.settings, key, value)
            if row is None:
                self.problem(f"8: the line calls {key}={value!r} written, which decides no row in the launcher's mode")
            elif rows.get(row) != held_value:
                self.problem(f"8: the line calls {key}={value!r} written, the file holds {row}={rows.get(row)!r}, "
                             f"not {held_value!r}")
        for key, (yours, now) in (lines.get("replaced") or {}).items():
            if self.w.player.get(key) != yours or cfg.settings.get(key) == yours:
                self.problem(f"8: the line calls the player's {key}={yours!r} replaced, the player's is "
                             f"{self.w.player.get(key)!r} and the launcher shows {cfg.settings.get(key)!r}")

    @staticmethod
    def decided(settings, key, value):
        """(the file row the launcher setting `key` decides with the launcher's `settings`, what the row holds for
        `value`; None: a value the file can't hold, the row removed); (None, None) when it decides none: the walk's own
        reading of docs/launcher.md's rows (no DLSS: the walk's card runs none)."""
        fsr3 = settings.get("present_effect") == "fsr3"
        output = settings.get("fsr3_output_resolution" if fsr3 else "resolution")
        removed = output not in RENDER_VALUES["output"]   # Default: all four render rows go
        if key in ("resolution", "fsr3_output_resolution"):
            if fsr3 != (key == "fsr3_output_resolution"):
                return None, None   # an output setting of the other mode
            return "output", None if removed else value
        if key == "present_effect":
            smaa_dropped = settings.get("forza_antialiasing") == "smaa" and settings.get("resolution_scale") not in (
                1, 2, 3)
            return "upscaler", (None if removed else "fsr3_" + settings["fsr3_mode"] if fsr3 else
                                None if smaa_dropped else "off")
        if key == "fsr3_mode":
            return ("upscaler", "fsr3_" + value) if fsr3 else (None, None)
        if key == "forza_antialiasing":
            if fsr3 or removed or (value == "fsr3_native" and output == "720p"):
                return None, None
            return "anti_aliasing", None if value == "smaa" and settings.get("resolution_scale") not in (1, 2, 3) \
                else value
        if key == "resolution_scale":
            return ("resolution_scale", None if value not in (1, 2, 3) else str(value)) if not removed else (None, None)
        if key in ingame.LAUNCHER_ROWS:
            text = _text(value)
            valid = valid_at_start(key, text) if key == "frame_rate" or key in VALID_AT_START else True
            return key, text if valid else None
        return None, None

    def check_seven(self, cfg, before, rows_then, known):
        """Invariant 7, at each look: a setting the look changed comes from a row the file holds otherwise than when
        the launcher last looked at it or wrote it (in any data folder: a move to a copy is no Save), or than a
        refused write of the launcher read it back since."""
        known, observed, known_all = known
        if known is None or any(row not in rows_then for row in (known_all or known)):
            return   # a file this launcher never looked at, or one written anew (rows it held are gone): its rows
                     # are what the game runs (the file wins)
        for key, value in before.items():
            if cfg.settings.get(key) != value and not any(
                    rows_then.get(row) != known.get(row) or (row in observed and rows_then.get(row) != observed[row])
                    for row in ROWS_OF.get(key, (key,))):
                self.problem(f"7: a look changed {key} {value!r} -> {cfg.settings.get(key)!r}, but its rows "
                             f"{ROWS_OF.get(key, (key,))} hold what the launcher last saw")

    # --- invariants 5 and 6 -------------------------------------------------------------------------------------
    def settled(self):
        """The launcher has looked at its data folder's file as it is now."""
        w = self.w
        record = w.cfg.d.get("graphics_rows") or {}
        return record.get("folder") == str(w.cfg.data_home()) and record.get("stamp") == w.stamp() and not w.unlooked

    def check(self):
        armed, self.w.armed = self.w.armed, ""   # the checks' own reads never meet an injected failure
        try:
            self._check()
        finally:
            self.w.armed = armed

    def _check(self):
        w = self.w
        if not self.settled():
            self._check_unsettled()
            return
        record = w.cfg.d["graphics_rows"]
        held = record.get("held") or {}
        warning = getattr(w.cfg, "_graphics_write_state", None) is not None
        pending = ingame.waiting(w.cfg)
        broken = w.stamp() is not None and not read_rows(w.file()) and w.file().read_bytes()[:20] != b'{"version": 1, "set'
        if broken and warning:
            pending = set(ingame.ROWS)   # a damaged file can't take a change until the game's next Save replaces it
        waits = warning and pending
        notes = ingame.in_game_notes(w.cfg)
        rows = w.rows()
        try:
            plan = w.plan()
            intended, play = w.run(True, with_file=False, plan=plan), w.run(True, plan=plan)
        except RuntimeError as error:
            self.problem(f"5: Play refuses to start: {error}")
            return
        exe = w.run(False)
        render_held = bool(set(held) & set(ingame.RENDER))
        # Play starts FSR 3 on Vulkan when the Graphics API is Direct3D 12 (fsr3.configure's --gpu_backend=vulkan); the
        # exe alone starts the API forza.toml names, and its start ignores that group there (it needs Vulkan): a
        # known difference (docs/launcher.md), so the exe is held to forza.toml's render values then.
        api_switched = w.cfg.settings.get("present_effect") == "fsr3" and "--gpu_backend=vulkan" in plan.argv and \
            flatten(parse_toml(render_toml(w.cfg))).get("gpu_backend", "vulkan") != "vulkan"
        alone = start_run(render_toml(w.cfg), [], {k: v for k, v in rows.items() if k not in ingame.RENDER})
        for key in RUN_KEYS:
            row = "render" if key in RENDER_RUN else key
            waiting = waits and (row == "render" and pending & set(ingame.RENDER) or key in pending)
            default = DEFAULT_RUN.get(key, _text(schema.BY_KEY[key].default) if key in schema.BY_KEY else None)
            want = intended.get(key, default)
            if not same_run(play.get(key, default), want, key) and not waiting:
                self.problem(f"5: Play runs {key}={play.get(key, default)!r}, the launcher shows {want!r}")
            exe_want = alone.get(key, default) if (row == "render" and (render_held or api_switched)) else want
            if not same_run(exe.get(key, default), exe_want, key) and not waiting:
                self.problem(f"5: the exe runs {key}={exe.get(key, default)!r}, the launcher shows {exe_want!r}")
        for key, reason in held.items():
            value = rows.get(key)
            if key in ingame.RENDER:
                if game_start_render({k: v for k, v in rows.items() if k in ingame.RENDER and v in RENDER_VALUES[k]},
                                     w.run(False, with_file=False)) is not None and key in ("upscaler", "anti_aliasing"):
                    self.problem(f"5: {key}={value!r} held, but a start runs it")
            elif isinstance(value, str) and valid_at_start(key, value):
                self.problem(f"5: {key}={value!r} held, but a start runs it")
            if ingame.SHOWN_IN.get(key, key) not in notes and key != "output":
                self.problem(f"5: {key} held without a note")
        for key, (kind, value, row) in w.ledger.items():
            shown = w.cfg.settings.get(key)
            if shown == value:
                continue
            if kind == "G" and row in held:
                continue
            if kind in ("G~", "G~!") and shown == row[1]:
                # the known window: a waiting change, then Saves away and back to the file's value, or a damaged file
                # the game's Saves wrote anew with that value; the status line names the row when the change is
                # written over that Save (or it still waits, with the warning)
                if kind == "G~!" or (waits and (ROW_OF.get(key, key) in pending or
                                                (key in RENDER_KEYS and pending & set(ingame.RENDER)))):
                    continue
                self.problem(f"6: the waiting {key}={shown!r} went over the last Save of it without a word")
                continue
            if kind == "L" and waits and (ROW_OF.get(key, key) in pending or
                                          (key in RENDER_KEYS and pending & set(ingame.RENDER))):
                continue   # that row's change waits for the file, and the status line says so
            self.problem(f"6: the latest change {key}={value!r} ({'Save' if kind == 'G' else 'launcher'}) "
                         f"is lost: the launcher shows {shown!r}")

        if w.free_look and not broken and pending - set(held):
            self.problem(f"6: a change still waits after a look at a free file: {sorted(pending)}")

    def _check_unsettled(self):
        """The launcher has not looked at the file as it is now (a Save landed since): a launcher change that is the
        latest of its row is in the file, or it waits with the status line saying so (invariant 6)."""
        w = self.w
        record = w.cfg.d.get("graphics_rows") or {}
        if record.get("folder") != str(w.cfg.data_home()) or record.get("stamp") in (ingame.UNKNOWN, None):
            return   # not looked at yet: the next look decides (invariant 1)
        if not w.file().exists() or not read_rows(w.file()):
            return   # deleted or damaged since: a change of the file by hand, or a Save cut short
        warning = getattr(w.cfg, "_graphics_write_state", None) is not None
        rows, wanted = w.rows(), ingame.rows_of(w.cfg)
        for key, (kind, value, _row) in w.ledger.items():
            if kind != "L" or key not in ("world_car_detail", "frame_rate", "world_shadow_filter"):
                continue
            # (a row the file lacks, or holds a value the start refuses, runs forza.toml's: the launcher's value)
            if w.cfg.settings.get(key) == value and key in rows and rows[key] != wanted.get(key) and not warning \
                    and isinstance(rows[key], str) and valid_at_start(key, rows[key]):
                self.problem(f"6: the launcher's {key}={value!r} is neither in the file nor said")


class WalkTests(unittest.TestCase):
    CI_DEPTH = 3
    # The events walked in CI at CI_DEPTH (every event at depth 2); FORZA_WALK_EVENTS=all walks every event deeper.
    CI_EVENTS = ("car", "fr90", "scale", "default", "smaa", "backend", "play", "exit", "switch-copy", "restart",
                 "update", "g-car", "g-fr60", "g-scale", "g-smaa", "g-fsr1", "fsr3out", "lock", "i-write",
                 "i-replace", "i-read",
                 "i-between", "damage", "delete")
    CI_STARTS = ("fresh", "taken in", "waiting, locked", "fresh, waiting", "waiting, Saved away", "waiting, outputs",
                 "waiting, met a Save", "waiting, written anew", "FSR 3 on", "fallback")
    # (the Save back, then a writer: enough for that known window; a Save of one row, then a look or a move)
    CI_START_DEPTH = {"waiting, Saved away": 2, "waiting, outputs": 2, "waiting, met a Save": 2,
                      "waiting, written anew": 1, "FSR 3 on": 2, "fallback": 2}
    # What invariant 8 must have checked in every walk of CI's starts (else it holds of nothing), and both forms of the
    # known window that rule 6 lets pass with their status line.
    CALLED = {("written", "frame_rate"), ("written", "resolution"), ("replaced", "resolution"),
              ("replaced", "frame_rate"), ("written", "fsr3_output_resolution"),
              ("written", "forza_antialiasing"), ("over Saves away and back", "frame_rate"),
              ("over a file written anew", "frame_rate")}

    def world(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(temp.cleanup)
        w = World(Path(temp.name))
        cfg = Config(w.path)
        cfg.advanced["data_root"] = str(w.a)
        cfg.online["mode"] = "offline"
        cfg.settings.update(frame_rate=60, resolution="1440p", resolution_scale=1, world_car_detail="console",
                            forza_antialiasing="game", swap_post_effect="fxaa")
        cfg.d["new_profile"] = False
        cfg.save()
        w.load()
        return w

    def starts(self, w, events):
        """The starting points: a fresh launcher with no file; one that took a Save in; one with a change waiting
        for the file (Frame rate 90 set while it was locked), the file still locked and free again."""
        out = []
        ingame.import_pending(w.cfg, lambda _t: None, lambda _m: None)
        out.append(("fresh", w.snapshot()))
        events["lock"]()
        events["fr90"]()
        events["lock"]()
        out.append(("fresh, waiting", w.snapshot()))
        w.restore(out[0][1])
        w.game_save({"frame_rate": "60", "world_car_detail": "ultra"}, changed_only=False)
        w.look()
        out.append(("taken in", w.snapshot()))
        events["lock"]()
        events["fr90"]()
        out.append(("waiting, locked", w.snapshot()))
        events["lock"]()
        out.append(("waiting", w.snapshot()))
        w.game_save({"frame_rate": "120"})   # a Save away from the value the waiting change has to replace
        out.append(("waiting, Saved away", w.snapshot()))
        # Several render settings waiting, one of them (FSR 3's output with Upscaling Off) in no row: the next Save and a
        # look, or a look that met a Save while the file was still locked and then any save (invariant 8's lines).
        w.restore(out[0][1])
        w.game_save({"frame_rate": "60", "output": "1440p", "upscaler": "off", "anti_aliasing": "game"},
                    changed_only=False)
        w.look()
        events["lock"]()
        w.launcher(lambda cfg: cfg.settings.update(frame_rate=90, resolution="1080p", fsr3_output_resolution="1080p",
                                                   fsr3_mode="balanced"))
        locked = w.snapshot()
        events["lock"]()
        out.append(("waiting, outputs", w.snapshot()))
        w.restore(locked)
        w.game_save({"frame_rate": "120"})   # (away from what the waiting change replaces, and back: rule 6's line)
        w.game_save({"frame_rate": "60"})
        w.look()
        events["lock"]()
        out.append(("waiting, met a Save", w.snapshot()))
        # The same changes waiting when the file is damaged: the game writes it anew, Frame rate at the value the change
        # was made against, then the pair, so it holds every row again (the known window's other form).
        w.restore(locked)
        events["lock"]()
        events["damage"]()
        events["g-fr60"]()
        events["g-smaa"]()
        out.append(("waiting, written anew", w.snapshot()))
        # Rows the launcher wrote that are not one setting taken back: FSR 3 on with a Resolution preset (1440p)
        # other than its output (4K), so Output is FSR 3's; FSR Native AA at 720p, where Play runs (and the file
        # holds) the game's own anti-aliasing instead.
        w.restore(out[0][1])
        w.launcher(lambda cfg: cfg.settings.update(present_effect="fsr3", fsr3_mode="quality",
                                                   fsr3_output_resolution="4k"))
        out.append(("FSR 3 on", w.snapshot()))
        w.restore(out[0][1])
        w.launcher(lambda cfg: cfg.settings.update(forza_antialiasing="fsr3_native"))
        w.launcher(lambda cfg: cfg.settings.update(resolution="720p"))
        assert w.rows().get("anti_aliasing") == "game", w.rows()
        out.append(("fallback", w.snapshot()))
        return out

    def walk(self, depth, names):
        w = self.world()
        walk = Walk(w, self)
        hooks = walk.hooks()
        for hook in hooks:
            hook.start()
        self.addCleanup(lambda: [hook.stop() for hook in hooks])
        events = walk.events()
        starts = self.starts(w, events)
        shallow = {}
        if os.environ.get("FORZA_WALK_EVENTS") != "all":
            starts = [(name, snap) for name, snap in starts if name in self.CI_STARTS]
            shallow = self.CI_START_DEPTH
        names = [n for n in names if n in events]
        found, seen, steps = {}, set(), 0
        frontier = [(name, (), snap) for name, snap in starts]
        began = time.monotonic()
        for level in range(depth):
            nxt = []
            for start, path, snap in frontier:
                for name in names:
                    w.restore(snap)
                    w.problems = []
                    w.injected = w.free_look = False
                    try:
                        events[name]()
                    except Exception as error:   # an event that raises is a finding too
                        w.problems.append(f"raised {type(error).__name__}: {error}")
                    steps += 1
                    key = hashlib.sha1(w.key().encode()).digest() if not w.problems else None
                    if key in seen:
                        continue   # walked already: the same checks, the same steps after it
                    walk.check()
                    seq = (start, *path, name)
                    for problem in w.problems:
                        found.setdefault(problem, seq)
                    if w.problems:
                        continue   # its later steps would repeat the finding
                    seen.add(key)
                    if level + 1 < min(depth, shallow.get(start, depth)):   # the last level: no snapshot to keep
                        nxt.append((start, (*path, name), w.snapshot()))
            frontier = nxt
        self.called = w.called
        self.stats = (depth, len(names), steps, len(seen), time.monotonic() - began)
        return found

    def report(self, found):
        return "\n".join(f"{problem}\n    after: {' > '.join(seq)}" for problem, seq in sorted(found.items()))

    def test_every_sequence_keeps_the_invariants(self):
        depth = int(os.environ.get("FORZA_WALK_DEPTH", self.CI_DEPTH))
        names = list(Walk(None, self).events_names()) if os.environ.get("FORZA_WALK_EVENTS") == "all" else \
            list(self.CI_EVENTS)
        found = self.walk(depth, names)
        if os.environ.get("FORZA_WALK_STATS"):
            print("\nwalk: depth %d, %d events, %d steps, %d states, %.1f s" % self.stats, file=sys.stderr)
        self.assertFalse(found, "\n" + self.report(found))
        self.assertLessEqual(self.CALLED, self.called)

    def test_the_known_window_of_a_file_written_anew_is_let_pass_only_with_its_line(self):
        # A waiting Frame rate 90, a damaged file the game writes anew with 60: 90 is written over that Save. Rule 6 lets
        # that pass while the status line says so; not without the line, and not when the file was never damaged.
        for case, line, damaged, wanted in (("said", True, True, ""), ("no line", False, True, "without a word"),
                                            ("not damaged", True, False, "is lost")):
            with self.subTest(case=case):
                w = self.world()
                walk = Walk(w, self)
                hooks = walk.hooks()
                if not line:
                    hooks.append(patch.object(ingame, "_written_line", new=lambda *_a: "Applied."))
                if not damaged:
                    hooks.append(patch.object(World, "file_lost", new=lambda _w: None))
                for hook in hooks:
                    hook.start()
                try:
                    events = walk.events()
                    w.restore(dict(self.starts(w, events))["waiting, written anew"])
                    w.problems = []
                    events["car"]()
                    walk.check()
                finally:
                    for hook in hooks:
                        hook.stop()
                self.assertEqual(w.cfg.settings["frame_rate"], 90)
                problems = [p for p in w.problems if "frame_rate" in p]
                if wanted:
                    self.assertTrue(any(wanted in p for p in problems), w.problems)
                else:
                    self.assertFalse(w.problems)

    def test_every_event_once_and_twice(self):
        found = self.walk(2, list(Walk(None, self).events_names()))
        self.assertFalse(found, "\n" + self.report(found))


def _names(self):
    fake = World.__new__(World)
    return Walk(fake, None).events().keys()


Walk.events_names = _names


if __name__ == "__main__":
    unittest.main()
