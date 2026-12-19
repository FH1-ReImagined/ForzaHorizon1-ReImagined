#!/usr/bin/env python3
"""The FH1 Tracks ids of an imported circuit (#1127), from tools/circuit_ids.json.

An imported circuit no longer replaces Colorado's free-roam row (317): it has rows of its own,
in a block FH1 does not use (its own Tracks ids run 16..1147, the Rally Expansion's merge
database 1112..1147, fh1track's DLC 740-743 and 4000-4999). Circuit n of the table owns
first + block * n .. first + block * n + block - 1:
  the first id   its free-drive row (a copy of row 317 on the circuit's world)
  the next ids   its race rows: race row of FM4 ribbon N = base + 1 + N (ribbons 0..8), by FM4's
                 own ribbon number, not by position, so an id never moves when more layouts
                 are imported later (Le Mans, AmalfiGP and NurburgringF1 have no ribbon 0:
                 their main layout's race row is base + 2 or base + 6)
Ribbons 9 and up go to overflow keys appended to the table: "<key>~2" holds ribbons 9..18
(its base + ribbon - 9), "<key>~3" ribbons 19..28, and so on. An overflow key owns no
free-drive row. Add one only when such a ribbon is imported.
The table is append-only, so a circuit keeps its ids on every PC and in every save.

FM1 circuits (#930) have keys of their own, all beginning with "fm1" (tools/fm1_tracks.py staged_name in lower
case): fm1tsukuba is FM1's Tsukuba beside FM4's tsukuba, fm1tokyo a circuit only FM1 has.

Usage: tools/circuit_ids.py KEY   prints the circuit's free-drive and first race row ids.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# beside this file; the packaged launcher's frozen copy of this module sits one folder above
# its tools folder, which holds the table (forza-launcher.spec)
TABLE = next((p for p in (os.path.join(HERE, "circuit_ids.json"), os.path.join(HERE, "tools", "circuit_ids.json"))
              if os.path.isfile(p)), os.path.join(HERE, "circuit_ids.json"))


class UnknownCircuit(KeyError):
    pass


def load(path=TABLE):
    with open(path, encoding="utf-8") as f:
        table = json.load(f)
    first, block, keys = int(table["first"]), int(table["block"]), list(table["circuits"])
    if len(set(keys)) != len(keys) or any(k != k.lower() for k in keys) or any(
            "~" in k and k.split("~")[0] not in keys for k in keys):
        raise ValueError(f"{path}: keys must be unique and lower case")
    return first, block, keys


def block_of(key, path=TABLE):
    """(free-drive row id, ids of the race rows that follow it) for circuit `key` (its track
    folder in lower case)."""
    first, block, keys = load(path)
    try:
        n = keys.index(key.lower())
    except ValueError:
        raise UnknownCircuit(f"{key} has no Tracks ids in tools/circuit_ids.json: add it at the end") from None
    base = first + block * n
    return base, list(range(base + 1, base + block))


def free_row(key, path=TABLE):
    if "~" in key:
        raise ValueError(f"{key} is an overflow block: it has no free-drive row")
    return block_of(key, path)[0]


def race_row(key, ribbon=0, path=TABLE):
    """The race row of FM4 ribbon `ribbon` (its Ribbon_NN number) of circuit `key`."""
    if "~" in key or ribbon < 0:
        raise ValueError(f"{key} ribbon {ribbon}: give the circuit's key and a ribbon >= 0")
    first, block, _ = load(path)
    per_block = block - 1          # base + 1 .. base + 9 in the circuit's own block
    if ribbon < per_block:
        return block_of(key, path)[1][ribbon]
    n, off = divmod(ribbon - per_block, block)
    over = f"{key.lower()}~{n + 2}"
    try:
        base = block_of(over, path)[0]
    except UnknownCircuit:
        raise UnknownCircuit(f"{key} ribbon {ribbon} needs the overflow key {over!r} in "
                             "tools/circuit_ids.json: add it at the end") from None
    return base + off


def source_of(key):
    """The game a circuit's scenery is from, by its key: "FM1" or "FM4"."""
    return "FM1" if key.lower().startswith("fm1") else "FM4"


def owner_of(track_id, path=TABLE):
    """The key of the circuit whose block holds `track_id` (an overflow block's circuit), or None."""
    first, block, keys = load(path)
    n, off = divmod(track_id - first, block)
    return keys[n].split("~")[0] if track_id >= first and 0 <= n < len(keys) else None


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__.split("\n\n")[-1])
    print(free_row(sys.argv[1]), race_row(sys.argv[1]))
