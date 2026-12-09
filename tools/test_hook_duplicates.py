"""tools/hook_duplicates.py on made-up sources, and on this repository's own (#1080)."""
from pathlib import Path
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hook_duplicates as hd  # noqa: E402

CMAKE = """\
set(FORZA_SOURCES
    src/a.cpp
    src/b.cpp
)
if(FORZA_D3D_TRACE)
    list(APPEND FORZA_SOURCES src/trace.cpp)
endif()
"""
NATIVE_PAUSE = """\
function(forza_apply_native_pause target)
    if(FORZA_NATIVE_PAUSE AND FORZA_TITLE_UPDATE STREQUAL "4")
        target_compile_definitions(${target} PRIVATE FORZA_NATIVE_PAUSE=1)
    elseif(FORZA_NATIVE_PAUSE AND FORZA_TITLE_UPDATE STREQUAL "0")
        set(disc_home "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../src/home.cpp")
        target_sources(${target} PRIVATE "${disc_home}")
        set_source_files_properties("${disc_home}" PROPERTIES COMPILE_DEFINITIONS FORZA_DISC_PAUSE_HOME=1)
    endif()
endfunction()
"""
GUARD = '#include "guest_addr.h"\n'


class Repo:
    """A made-up repository: forza-recomp/ with the two CMake files and the given sources."""

    def __init__(self, files):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        files = {"CMakeLists.txt": CMAKE, "cmake/NativePause.cmake": NATIVE_PAUSE,
                 "src/a.cpp": "", "src/b.cpp": "", "src/home.cpp": "", "src/trace.cpp": "",
                 "src/guest_addr.h": "#pragma once\n", **files}
        for name, text in files.items():
            path = self.root / "forza-recomp" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(text), encoding="utf-8")

    def __enter__(self):
        return hd.duplicates(self.root)

    def __exit__(self, *_):
        self.dir.cleanup()


def hook(name, body="__imp__{}(ctx, base);"):
    return f'extern "C" REX_FUNC({name}) {{\n  {body.format(name)}\n}}\n'


class HookDuplicates(unittest.TestCase):
    def test_issue_1080_disc_pause_file_and_disc_branch(self):
        # A disc-only branch of a shared file and the disc pause file both hook the bind.
        a = GUARD + "#if FORZA_TU4\n" + hook("sub_82000000") + "#else\n" + hook("sub_8271B408") + "#endif\n"
        home = "#if defined(FORZA_DISC_PAUSE_HOME)\n" + hook("sub_8271B408") + "#endif\n"
        with Repo({"src/a.cpp": a, "src/home.cpp": home}) as report:
            self.assertEqual(list(report), ["disc"])
            (name, places), = report["disc"]
            self.assertEqual(name, "sub_8271B408")
            self.assertEqual(sorted(places), [("src/a.cpp", 7), ("src/home.cpp", 2)])

    def test_branches_of_one_chain_are_not_duplicates(self):
        a = GUARD + "#if FORZA_TU4\n" + hook("sub_82000000") + "#elif defined(_WIN32)\n" + \
            hook("sub_82000000") + "#else\n" + hook("sub_82000000") + "#endif\n"
        with Repo({"src/a.cpp": a}) as report:
            self.assertEqual(report, {})

    def test_unknown_condition_in_two_files_is_a_duplicate(self):
        b = "#ifdef _WIN32\n" + hook("sub_82000000") + "#endif\n"
        with Repo({"src/a.cpp": hook("sub_82000000"), "src/b.cpp": b}) as report:
            self.assertEqual(len(report), 4)  # every flavour

    def test_commented_out_and_inactive_definitions_are_ignored(self):
        a = "// " + hook("sub_82000000") + "/*\n" + hook("sub_82000000") + "*/\n#if 0\n" + \
            hook("sub_82000000") + "#endif\n" + "#if FORZA_D3D_TRACE\n" + hook("sub_82000000") + "#endif\n"
        with Repo({"src/a.cpp": a, "src/b.cpp": hook("sub_82000000")}) as report:
            self.assertEqual(report, {})

    def test_names_through_defines_headers_and_macros(self):
        header = "#pragma once\n#define Bind sub_8271B408\n"
        a = '#include "names.h"\n' + hook("Bind")
        b = "#define POINT(id, function) \\\n  extern \"C\" REX_FUNC(function) { (void)id; }\n" \
            "POINT(1, sub_8271B408)\n"
        with Repo({"src/names.h": header, "src/a.cpp": a, "src/b.cpp": b}) as report:
            self.assertEqual(sorted(report["disc"][0][1]), [("src/a.cpp", 2), ("src/b.cpp", 3)])

    def test_title_update_names_follow_the_address_table(self):
        # sub_82100000 is renamed to TU4's sub_82200000, which another file hooks directly.
        table = "#define sub_82100000 sub_82200000\n#define __imp__sub_82100000 __imp__sub_82200000\n"
        b = GUARD + "#if FORZA_TU4\n" + hook("sub_82200000") + "#endif\n"
        with Repo({"src/tu4_addresses.h": table, "src/a.cpp": hook("sub_82100000"),
                   "src/b.cpp": b}) as report:
            self.assertEqual(sorted(report), ["Title Update 4", "Title Update 4, native pause off"])

    def test_native_pause_off_has_no_disc_pause_file(self):
        with Repo({"src/a.cpp": hook("sub_8271B408"), "src/home.cpp": hook("sub_8271B408")}) as report:
            self.assertEqual(list(report), ["disc"])

    def test_this_repository(self):
        report = hd.duplicates(Path(__file__).resolve().parent.parent)
        self.assertEqual(report, {}, "\n".join(f"{f}: {found}" for f, found in report.items()))


if __name__ == "__main__":
    unittest.main()
