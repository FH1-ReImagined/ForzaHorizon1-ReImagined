#!/usr/bin/env python3
"""Fail when one build of the game defines the same guest function hook twice (#1080).

Each `extern "C" REX_FUNC(sub_XXXXXXXX) { ... }` replaces one recompiled guest function, so a
build may define it once. Two definitions link only after a duplicate symbol error, and only in
the build that compiles both, which is easy to miss when the other executable is the one built
and tested (the disc build in #1080).

For each build flavour (the disc and Title Update 4 executables, with the native pause menu on
and off) this reads the sources the CMake files give that flavour (set(FORZA_SOURCES ...) in
forza-recomp/CMakeLists.txt, and the disc pause file cmake/NativePause.cmake adds) and keeps the
lines its #if / #ifdef / #ifndef / #elif / #else select. Conditions on FORZA_TU4,
FORZA_TITLE_UPDATE, FORZA_NATIVE_PAUSE, FORZA_DISC_PAUSE_HOME and the two trace options (off) are
evaluated; any other macro (_WIN32, __APPLE__, ...) is unknown, so all its branches are kept, but
two definitions in different branches of the same unknown #if chain are not a duplicate. A name
given through a file's own `#define Name sub_XXXXXXXX` is followed, and in the Title Update 4
flavours renamed through src/tu4_addresses.h, as the compiler does.

What it cannot see: hooks a function-like macro writes (src/debug/d3d_trace_hooks.inc), files
#included into a source, the opt-in trace sources CMake appends (FORZA_D3D_TRACE,
FORZA_LIST_TRACE), and a definition whose `{` follows something other than whitespace. The
linker still catches those, in the build that has them.

Usage: hook_duplicates.py [REPO]   (default: the repository holding this script)
"""
import itertools
import re
import sys
from pathlib import Path

# Macros this scan evaluates; any other is unknown (both branches kept).
CONTROLLED = ("FORZA_TU4", "FORZA_TITLE_UPDATE", "FORZA_NATIVE_PAUSE", "FORZA_DISC_PAUSE_HOME",
              "FORZA_D3D_TRACE", "FORZA_LIST_TRACE")
DEFINITION = re.compile(r"\bREX_FUNC\(\s*(sub_[0-9A-Fa-f]{8})\s*\)\s*\{")
DEFINITION_NAME = re.compile(r"\bREX_FUNC\(\s*(\w+)\s*\)\s*\{")
DIRECTIVE = re.compile(r"^\s*#\s*(if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b(.*)$")
ALIAS = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*$")
UNDEF = re.compile(r"^\s*#\s*undef\s+([A-Za-z_]\w*)")


INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"]+)"')
MACRO = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)\(([^)]*)\)(.*)$")


def strip_comments(text):
    """Comments and string literals blanked (#include lines kept), line breaks kept."""
    def blank(m):
        return m.group(0) if m.group(0).lstrip().startswith("#") else re.sub(r"[^\n]", " ", m.group(0))
    return re.sub(r'^[ \t]*#[ \t]*include[^\n]*|/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"', blank, text,
                  flags=re.S | re.M)


def evaluate(expr, macros):
    """True, False or None (depends on a macro outside CONTROLLED)."""
    def defined(m):
        name = m.group(1)
        return ("1" if name in macros else "0") if name in CONTROLLED else name
    expr = re.sub(r"\bdefined\s*\(?\s*([A-Za-z_]\w*)\s*\)?", defined, expr)
    expr = expr.replace("&&", " and ").replace("||", " or ")
    expr = re.sub(r"!(?!=)", " not ", expr)
    expr = re.sub(r"\b(\d+)[uUlL]*\b", r"\1", expr)
    names = []
    for name in re.findall(r"\b[A-Za-z_]\w*\b", expr):
        if name in ("and", "or", "not"):
            continue
        if name in CONTROLLED:
            expr = re.sub(rf"\b{name}\b", str(macros.get(name, 0)), expr)
        elif name not in names:
            names.append(name)
    results = set()
    for values in itertools.product((0, 1), repeat=len(names)):
        try:
            results.add(bool(eval(expr, {"__builtins__": {}}, dict(zip(names, values)))))
        except Exception:  # an expression this small evaluator does not follow
            return None
    return results.pop() if len(results) == 1 else None


class Unit:
    """One translation unit: a source and the project headers it #includes (once each)."""

    def __init__(self, macros, rename=None, root=None):
        self.macros, self.rename, self.root = macros, rename or {}, root
        self.aliases, self.chains, self.included, self.found = {}, 0, set(), []
        self.macros_writing = {}  # function-like macro -> which argument names the hook

    def resolve(self, m):
        name, hops = m.group(0), 0
        while name in self.aliases and hops < 8:
            name, hops = self.aliases[name], hops + 1
        return name

    def scan(self, text, where, folder=None, stack=None):
        """Adds (name, where, line, branches) for each hook definition the unit compiles;
        branches holds the (#if chain, branch) pairs of unknown conditions around it."""
        stack = [] if stack is None else stack
        depth = len(stack)
        kept, branches_at = [], []
        lines = strip_comments(text).split("\n")
        for i, line in enumerate(lines):  # a continued line joins its first; lines keep numbers
            j = i + 1
            while lines[i].endswith("\\") and j < len(lines):
                lines[i], lines[j], j = lines[i][:-1] + " " + lines[j], "", j + 1
        for line in lines:
            on = all(f["on"] for f in stack)
            m = DIRECTIVE.match(line)
            if m:
                kind, arg = m.group(1), m.group(2).strip()
                if kind.startswith("if"):
                    self.chains += 1
                    stack.append({"chain": self.chains, "branch": 0, "done": False, "on": False,
                                  "unknown": False, "outer": on})
                elif len(stack) > depth:
                    stack[-1]["branch"] += 1
                if len(stack) > depth and kind == "endif":
                    stack.pop()
                elif len(stack) > depth:
                    frame = stack[-1]
                    if kind in ("ifdef", "elifdef"):
                        arg = f"defined({arg.split()[0]})"
                    elif kind in ("ifndef", "elifndef"):
                        arg = f"!defined({arg.split()[0]})"
                    value = True if kind == "else" else evaluate(arg, self.macros)
                    frame["unknown"] = frame["unknown"] or value is None
                    frame["on"] = frame["outer"] and not frame["done"] and value is not False
                    frame["done"] = frame["done"] or value is True
                line = ""
            elif on and (macro := MACRO.match(line)):  # e.g. #define HOOK(point, function)
                params = [p.strip() for p in macro.group(2).split(",")]
                body = DEFINITION_NAME.search(macro.group(3))
                if body and body.group(1) in params:
                    self.macros_writing[macro.group(1)] = params.index(body.group(1))
                line = ""
            elif on and (alias := ALIAS.match(line)):  # hooks often say #define Name sub_X
                self.aliases[alias.group(1)] = alias.group(2)
                line = ""
            elif on and (undef := UNDEF.match(line)):
                self.aliases.pop(undef.group(1), None)
                line = ""
            elif on and (include := INCLUDE.match(line)) and folder:
                header = (folder / include.group(1)).resolve()
                if header.is_file() and header not in self.included and self.root in header.parents:
                    self.included.add(header)
                    self.scan(header.read_text(encoding="utf-8"), header, header.parent, stack)
                line = ""
            elif on and "REX_FUNC" in line:
                line = re.sub(r"\b[A-Za-z_]\w*\b", self.resolve, line)
            branches = tuple((f["chain"], f["branch"]) for f in stack if f["unknown"])
            for name, index in self.macros_writing.items() if on and line else ():
                for call in re.finditer(rf"\b{name}\s*\(([^()]*)\)", line):
                    args = [a.strip() for a in call.group(1).split(",")]
                    hook = re.sub(r"\w+", self.resolve, args[index]) if index < len(args) else ""
                    if re.fullmatch(r"sub_[0-9A-Fa-f]{8}", hook):
                        self.found.append((self.rename.get(hook, hook), where, len(kept) + 1, branches))
            kept.append(line if on else "")
            branches_at.append(branches)
        code = "\n".join(kept)
        for m in DEFINITION.finditer(code):
            line = code.count("\n", 0, m.start()) + 1
            name = self.rename.get(m.group(1), m.group(1))
            self.found.append((name, where, line, branches_at[line - 1]))
        return self.found


def definitions(text, macros, rename=None):
    """[(name, line, branches)] for one source with no includes followed (tests)."""
    return [(n, l, b) for n, _, l, b in Unit(macros, rename).scan(text, "-")]


def exclusive(a, b):
    chains = dict(a)
    return any(chain in chains and chains[chain] != branch for chain, branch in b)


def cmake_sources(repo):
    """The forza target's sources (set(FORZA_SOURCES ...)), the sources NativePause.cmake adds
    for the disc executable and the sources it gives FORZA_DISC_PAUSE_HOME."""
    recomp = repo / "forza-recomp"
    cmake = strip_cmake((recomp / "CMakeLists.txt").read_text(encoding="utf-8"))
    sources = []
    for block in re.findall(r"set\(FORZA_SOURCES\b(.*?)\)", cmake, re.S):
        sources += block.split()
    pause = strip_cmake((recomp / "cmake" / "NativePause.cmake").read_text(encoding="utf-8"))
    disc = pause[pause.find('FORZA_TITLE_UPDATE STREQUAL "0"'):]
    files = dict(re.findall(r'set\((disc_\w+)\s+"\$\{CMAKE_CURRENT_FUNCTION_LIST_DIR\}/\.\./([^"]+)"\)', disc))
    added = re.search(r"target_sources\(\$\{target\}\s+PRIVATE\s+([^)]*)\)", disc)
    defined = re.search(r"set_source_files_properties\(([^)]*)PROPERTIES\s+COMPILE_DEFINITIONS\s+"
                        r"FORZA_DISC_PAUSE_HOME=1", disc)
    if not sources or not files or not added or not defined:
        raise SystemExit("hook_duplicates: cannot read the source lists (CMake layout changed?)")
    pick = lambda text: [files[v] for v in re.findall(r"\$\{(disc_\w+)\}", text) if v in files]
    return ([s for s in sources if s.endswith((".cpp", ".cc", ".mm"))], pick(added.group(1)),
            pick(defined.group(1)))


def strip_cmake(text):
    return re.sub(r"#[^\n]*", "", text)


def tu4_renames(repo):
    header = repo / "forza-recomp" / "src" / "tu4_addresses.h"
    text = header.read_text(encoding="utf-8") if header.exists() else ""
    return dict(re.findall(r"^#define\s+(sub_[0-9A-Fa-f]{8})\s+(sub_[0-9A-Fa-f]{8})\b", text, re.M))


def flavours(repo):
    """{name: (macros, sources, {source: its own extra macros}, TU4 renames)}"""
    sources, disc_added, disc_defined = cmake_sources(repo)
    renames = tu4_renames(repo)
    disc = {"FORZA_TU4": 0, "FORZA_TITLE_UPDATE": 0}
    tu4 = {"FORZA_TU4": 1, "FORZA_TITLE_UPDATE": 4}
    home = {source: {"FORZA_DISC_PAUSE_HOME": 1} for source in disc_defined}
    return {
        "disc": (disc, sources + disc_added, home, None),
        "disc, native pause off": (disc, sources, {}, None),
        "Title Update 4": (dict(tu4, FORZA_NATIVE_PAUSE=1), sources, {}, renames),
        "Title Update 4, native pause off": (tu4, sources, {}, renames),
    }


def duplicates(repo):
    """{flavour: [(name, [(file, line), ...])]} for every hook a flavour defines twice."""
    recomp = (repo / "forza-recomp").resolve()
    report = {}
    for flavour, (macros, sources, own_macros, rename) in flavours(repo).items():
        seen = {}
        for source in sources:
            path = recomp / source
            if not path.exists():
                raise SystemExit(f"hook_duplicates: {source} is listed but missing")
            unit = Unit(dict(macros, **own_macros.get(source, {})), rename, recomp / "src")
            for name, where, line, branches in unit.scan(path.read_text(encoding="utf-8"), path,
                                                         path.parent):
                seen.setdefault(name, []).append((source, where.relative_to(recomp), line, branches))
        found = []
        for name, places in sorted(seen.items()):
            clash = [p for p in places
                     if any(q is not p and not (q[0] == p[0] and exclusive(p[3], q[3])) for q in places)]
            if clash:
                found.append((name, [(w.as_posix(), l) for _, w, l, _ in clash]))
        if found:
            report[flavour] = found
    return report


def main(argv):
    repo = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent
    report = duplicates(repo)
    for flavour, found in report.items():
        for name, places in found:
            where = ", ".join(f"forza-recomp/{s}:{l}" for s, l in places)
            print(f"{flavour}: REX_FUNC({name}) is defined more than once: {where}")
    if report:
        print("Each hook may be defined once per build: merge the definitions into one "
              "(see src/disc/pause_hooks.cpp).")
        return 1
    print(f"hook_duplicates: no hook is defined twice in any build: {'; '.join(flavours(repo))}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
