#!/usr/bin/env python3
"""The FH1 Tracks ids of an imported circuit (#1127), from tools/circuit_ids.json.

An imported circuit no longer replaces Colorado's free-roam row (317): it has rows of its own,
in a block FH1 does not use (its own Tracks ids run 16..1147, the Rally Expansion's merge
database 1112..1147, fh1track's DLC 740-743 and 4000-4999). Circuit n of the table owns
first + block * n .. first + block * n + block - 1:
  the first id   its free-drive row (a copy of row 317 on the circuit's world)
  the next ids   its race rows, one per layout (layout 0 first)
The table is append-only, so a circuit keeps its ids on every PC and in every save.

FM1 versions of a circuit (PR 933) get keys of their own (e.g. fm1roadamerica), appended.

Usage: tools/circuit_ids.py KEY   prints the circuit's free-drive and first race row ids.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = os.path.join(HERE, "circuit_ids.json")


class UnknownCircuit(KeyError):
    pass


def load(path=TABLE):
    with open(path, encoding="utf-8") as f:
        table = json.load(f)
    first, block, keys = int(table["first"]), int(table["block"]), list(table["circuits"])
    if len(set(keys)) != len(keys) or any(k != k.lower() for k in keys):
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
    return block_of(key, path)[0]


def race_row(key, layout=0, path=TABLE):
    races = block_of(key, path)[1]
    if not 0 <= layout < len(races):
        raise ValueError(f"layout {layout} is outside {key}'s block")
    return races[layout]


def owner_of(track_id, path=TABLE):
    """The key of the circuit whose block holds `track_id`, or None."""
    first, block, keys = load(path)
    n, off = divmod(track_id - first, block)
    return keys[n] if track_id >= first and 0 <= n < len(keys) else None


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__.split("\n\n")[-1])
    print(free_row(sys.argv[1]), race_row(sys.argv[1]))
