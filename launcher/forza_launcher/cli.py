"""Entry point: the window, or a few command-line modes.

  forza-launcher                 open the launcher
  forza-launcher --dry-run       print the forza.toml and command line Play would use (nothing is written)
  forza-launcher --live-server SCRIPT [args]   run the Forza Live server (the frozen app does this
                                 for the local server, so the player needs no Python)
  forza-launcher --run-script SCRIPT [args]   run a bundled Python tool (the frozen app has no Python)
  forza-launcher --extract PACKAGE [--root DIR]   extract your Games on Demand package without the window
  forza-launcher --build [--root DIR] [--jobs N] [--clean]   build the game without the window (prints
                                 `progress <0..1> <text>` lines; stdout and stderr are UTF-8)
  forza-launcher --prepare [--game PATH] [--title-update PATH | --base] [--accept-microsoft-license]
                 [--jobs N] [--download-toolchain]   set up the game in the data folder of its own (--data,
                                 RECOMPLAUNCHER_DATA or portable.txt) without the window: checks, extracts,
                                 builds; progress lines in UTF-8 and documented exit codes (prepare.py)
  forza-launcher --version
  forza-launcher --vulkan-devices FILE   write this PC's Vulkan devices to FILE (the launcher runs it, #672)
  forza-launcher --web-view-probe   check that the website account window can start (the launcher runs it, #852)

  --data DIR (with the window, --dry-run, --extract, --build and --prepare): keep everything of this copy in DIR
  (settings, saves, DLC, game files, tools, the build) instead of the usual folders (paths.portable_root).
"""
import os
import runpy
import sys

from . import __version__
from .builder import Reporter


def run_live_server(argv):
    script = argv[0]
    sys.argv = [script] + argv[1:]
    import os
    sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
    runpy.run_path(script, run_name="__main__")


def dry_run():
    from . import game
    from .config import Config
    if sys.platform == "win32":
        utf8_stdio()   # as --extract: its lines name the data folder, which may have any letters (#1040)
    cfg = Config()
    install, looked = game.find_game(cfg)
    if install is None:
        print(game.missing_message(looked))
        return 1
    plan = game.build_plan(cfg, install, write=False)
    from . import gpu
    detected = cfg.gpu.get("detected", "")
    found = gpu.display_name(cfg.gpu.get("name", "")) or (gpu.label(detected) if detected else "no")
    print(f"# graphics card: {gpu.label(cfg.gpu_vendor())} (detected: {found})")
    from . import specs
    print(f"# {specs.describe(cfg.pc_specs())}")
    print(f"# {plan.toml_path}")
    print(plan.toml_text, end="")
    print("# environment")
    for k, v in sorted(plan.env.items()):
        print(f"{k}={v}")
    for k in plan.unset:
        print(f"unset {k}")
    print("# command (in %s)" % plan.cwd)
    print(plan.command_line())
    if plan.server_argv:
        print("# local server\n" + " ".join(plan.server_argv))
    for n in plan.notes:
        print("# note: " + n)
    return 0


def headless_extract(argv):
    import argparse
    from pathlib import Path
    from .config import Config
    ap = argparse.ArgumentParser(prog="forza-launcher --extract")
    ap.add_argument("package", help="the Games on Demand package (4D5309C9/00007000/<name>), next to its .data folder")
    ap.add_argument("--root", help="data root (default: the launcher's); the game goes to ROOT/game")
    if sys.platform == "win32":
        utf8_stdio()   # as --build: lines naming folders with any letters, read by another program (#1040)
    a = ap.parse_args(argv)
    from . import datafolder, installer
    root = Path(a.root) if a.root else Config().data_home()
    chars = datafolder.unbuildable_chars(root)     # Windows (#1040): nothing is extracted into a data folder that
    if chars:                                      # the build and the game would refuse
        print(f"extraction failed: {datafolder.unbuildable_message(root, chars)}", file=sys.stderr)
        return 1
    last = {"pct": -1}

    def progress(done, total, name):
        pct = int(100 * done / total) if total else 100
        if pct != last["pct"] and pct % 5 == 0:
            last["pct"] = pct
            print(f"extracting: {pct}% ({done / 2**30:.1f} of {total / 2**30:.1f} GB)", flush=True)
    from . import builder
    try:
        installer.resolve_package(a.package)     # a mistyped package or --root leaves no folder behind
        # one at a time with a build of this data folder (a window, --build, --prepare)
        with builder.build_lock(root, holder=builder.HOLDER_EXTRACT, then=builder.THEN_EXTRACT):
            total = installer.extract_game(a.package, root / "game", progress, note=print)
    except (installer.InstallError, builder.BuildBusy) as e:
        print(f"extraction failed: {e}", file=sys.stderr)
        return 1
    print(f"extracted {total / 2**30:.1f} GB to {root / 'game'}")
    return 0


def utf8_stdio():
    """Make stdout and stderr UTF-8 (never failing on a character), one line at a time. Python writes a pipe in
    the Windows code page otherwise, and a path with a letter outside it ends the run with an encoding error.
    A stream that cannot be reconfigured (none at all in the windowless exe without a pipe) is left alone."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
            except (OSError, ValueError):
                pass


PROGRESS_STEP = 0.002      # a line is printed when the number moves this much, or when the stage changes
PROGRESS_TEXT_MAX = 120    # characters in the whole line


PROGRESS_BEFORE_DONE = 0.999   # 1.000 is only printed by the final line, after the builder says it is done


def progress_line(fraction, text):
    """`progress <0..1 with 3 decimals> <text>`: one line, at most 120 characters."""
    text = "".join(c if c.isprintable() else " " for c in str(text))   # no ESC, BEL, NUL or line breaks
    text = " ".join(text.split())
    line = f"progress {min(1.0, max(0.0, fraction)):.3f} {text}".rstrip()
    return line if len(line) <= PROGRESS_TEXT_MAX else line[:PROGRESS_TEXT_MAX - 1].rstrip() + "…"


class ProgressConsole(Reporter):
    """The command-line build reporter: log lines as they come, `== status` lines, and progress lines for a
    parent process. The number never goes down. `base` and `span` place the build inside a larger run."""

    def __init__(self, out=None, base=0.0, span=1.0):
        self._out = out
        self.base, self.span = base, span
        self.fraction = -1.0       # the last number printed
        self.text = ""             # the last text printed
        self.stage = ""            # the latest status text, shown when progress gives no detail

    def _print(self, line):
        print(line, file=self._out or sys.stdout, flush=True)

    def log(self, text):
        self._print(text)

    def status(self, text):
        self._print(f"== {text}")
        self.stage = text
        self._emit(max(self.fraction, self.base), text, new_stage=True)

    def progress(self, fraction, detail=""):
        # _emit is the guard that keeps the number from going down; this only places it in the run.
        done = fraction >= 1.0
        value = self.base + self.span * min(1.0, max(0.0, fraction))
        self._emit(value if done else min(value, self.base + self.span * PROGRESS_BEFORE_DONE), detail or self.stage)

    def _emit(self, fraction, text, new_stage=False):
        text = text or self.stage
        if new_stage and text == self.text and fraction == self.fraction:
            return
        if not new_stage and fraction - self.fraction < PROGRESS_STEP and not (fraction >= 1.0 > self.fraction):
            return
        self.fraction, self.text = fraction, text
        self._print(progress_line(fraction, text))

    def cancelled(self):
        return False


def headless_build(argv):
    utf8_stdio()
    import argparse
    from pathlib import Path
    from . import builder, paths
    from .config import Config
    ap = argparse.ArgumentParser(prog="forza-launcher --build")
    ap.add_argument("--root", help="data root (default: the launcher's)")
    ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--clean", action="store_true")
    ap.add_argument("--accept-microsoft-license", action="store_true")
    ap.add_argument("--title-update", default="",
                    help="your Title Update 4 package, a zip holding it or a folder (default: the one set in the "
                         "launcher; TU4 is recommended: Horizon Rally, 1000 Club)")
    ap.add_argument("--base", action="store_true", help="build the base game, without a title update")
    ap.add_argument("--download-toolchain", action="store_true",
                    help="use the pinned LLVM, CMake and ninja even when the system has them")
    a = ap.parse_args(argv)
    cfg = Config()
    root = Path(a.root) if a.root else cfg.data_home()

    opts = builder.Options(root, a.jobs, accept_ms_license=a.accept_microsoft_license, clean=a.clean,
                           title_update="" if a.base else (str(Path(a.title_update).expanduser().resolve()) if a.title_update
                                                else cfg["tu_package"].strip()),
                           prefer_downloaded=a.download_toolchain, holder=builder.HOLDER_BUILD)
    try:
        game_files = cfg.game_files() if paths.IS_MACOS and not a.root else root / "game"
        rt = builder.run_build(opts, ProgressConsole(), game_files)
    except builder.BuildError as e:
        print(f"build failed: {e}", file=sys.stderr)
        return 1
    print(f"runtime: {rt}")
    return 0


PREPARE_ARG = "--prepare"


def _guarded(fn, *args, code=1, last_line=None):
    """A command-line mode: an exception it raises prints its traceback to stderr (when the windowless program has
    one) and ends the mode with `code`. It never reaches the frozen program's "Unhandled exception" dialog, which
    nobody may see (a build's tool started from a service) and which keeps the process waiting. SystemExit passes
    through with its own code. `last_line(exception)`: a documented last line printed after it (--prepare)."""
    try:
        result = fn(*args)
    except SystemExit:
        raise
    except Exception as e:
        import traceback
        stream = sys.stderr
        if stream is not None:
            try:
                traceback.print_exc(file=stream)
                stream.flush()
            except Exception:
                pass
        if last_line is not None and sys.stdout is not None:
            try:
                print(last_line(e), file=sys.stdout, flush=True)
            except Exception:
                pass
        return code
    return 0 if result is None else result


PREPARE_NO_LOG = "the error printed above on standard error"


def _prepare_last_line(e) -> str:
    """--prepare's documented last line after an error it did not catch itself. Its log is written in P only
    when P already exists: logging there would make P/config, and the window's next start would take that P."""
    from . import paths, prepare as prepare_mode
    try:
        root = paths.portable_root()
        exists = root is not None and root.is_dir()
    except Exception:
        exists = False
    log = paths.log_error("--prepare", e) if exists else PREPARE_NO_LOG
    return prepare_mode.LINE_UNEXPECTED.format(error=prepare_mode.one_line(f"{type(e).__name__}: {e}"), log=log)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--live-server"]:
        if sys.platform == "win32":
            utf8_stdio()   # its log lines may name the data folder, which may have any letters now (#1040)
        return _guarded(run_live_server, argv[1:])
    if argv[:1] == ["--run-script"]:
        if sys.platform == "win32":
            utf8_stdio()   # a bundled tool's lines reach the build log as UTF-8, not the ANSI code page (#1040)
        return _guarded(run_live_server, argv[1:])  # the same runner: a script with its folder on sys.path
    prepare = PREPARE_ARG in (argv[:argv.index("--")] if "--" in argv else argv)   # never after "--"
    if prepare:
        utf8_stdio()   # before anything prints: every line of --prepare is UTF-8, errors and tracebacks too
    from . import paths
    try:
        argv, data = paths.split_data_arg(argv)
    except ValueError as e:
        utf8_stdio()   # the folder named may hold letters outside the Windows code page
        print(f"forza-launcher: {e}", file=sys.stderr)
        return 64 if prepare else 2   # --prepare's 2 means "wrong input"
    if data is not None:
        paths.set_data_arg(data)
    if prepare:
        from . import prepare as prepare_mode
        argv.remove(PREPARE_ARG)
        return _guarded(prepare_mode.main, argv, code=prepare_mode.EXIT_UNEXPECTED,   # its own 70 and last line
                        last_line=_prepare_last_line)
    if argv[:1] == ["--vulkan-devices"]:
        from . import vulkan_probe
        return _guarded(vulkan_probe.main, argv[1:])
    if argv[:1] == ["--web-view-probe"]:
        from .ui import web_view
        return _guarded(web_view.probe_main, argv[1:])
    if argv[:1] == ["--version"]:
        print(__version__)
        return 0
    if argv[:1] == ["--extract"]:
        return _guarded(headless_extract, argv[1:])
    if argv[:1] == ["--build"]:
        return _guarded(headless_build, argv[1:])
    if argv[:1] == ["--dry-run"]:
        return _guarded(dry_run)
    if sys.platform == "darwin" and not getattr(sys, "frozen", False):
        if os.environ.pop("FH1_NATIVE_LAUNCHER_STARTED", None) != "1":
            from .macos_app import start_source_launcher
            start_source_launcher(argv)
    from .ui.window import run         # the window reports its own errors (as before)
    return run(argv)
