"""CI helper: stage the Linux SDK as a player's launcher does (builder.ensure_sdk, #1195): a copy
of the unpacked pinned nightly with the overlay archive applied over it (its trees of include/ and
share/rexglue/ replace the nightly's whole). The game-source tests of the sdk-linux job compile
against the result, so they see the headers players' builds see.
  ci_stage_sdk.py NIGHTLY_PREFIX OVERLAY.tar.gz OUT_PREFIX"""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from forza_launcher import builder  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("nightly", type=Path)
ap.add_argument("overlay", type=Path)
ap.add_argument("out", type=Path)
a = ap.parse_args()
if not (a.nightly / "lib/cmake/rexglue").is_dir():
    sys.exit(f"{a.nightly} is not an unpacked SDK nightly (no lib/cmake/rexglue)")
stage = a.out.with_name(a.out.name + ".part")
shutil.rmtree(stage, ignore_errors=True)
shutil.rmtree(a.out, ignore_errors=True)
# A real copy, not links: the overlay's files are written over the copy's.
shutil.copytree(a.nightly, stage, symlinks=True)
builder.apply_overlay(a.overlay, stage)
for rel in ("include/rex/version.h", "share/rexglue/rex_app.cpp", "lib/librexruntime.so"):
    if not (stage / rel).is_file():
        sys.exit(f"the staged SDK has no {rel}")
stage.rename(a.out)
trees = builder.overlay_trees(a.overlay)
print(f"staged {a.out}: nightly {a.nightly} with {a.overlay.name} ({len(trees)} trees replaced: "
      + ", ".join(trees) + ")")
