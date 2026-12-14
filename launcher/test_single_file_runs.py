"""Every launcher test file must also run by itself from the repository root (python3 -m unittest
launcher/test_X.py, as tools/prerelease.sh does), not only under discover, which puts launcher/ on the path.
A file that imports forza_launcher at module level has to set up the import path itself."""
import ast
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _is_launcher_import(node):
    if isinstance(node, ast.ImportFrom):
        return node.level == 0 and (node.module or "").split(".")[0] == "forza_launcher"
    if isinstance(node, ast.Import):
        return any(a.name.split(".")[0] == "forza_launcher" for a in node.names)
    return False


def _walk_module_level(stmt):
    """Nodes of one top-level statement, without looking inside functions and classes (they run later)."""
    stack = [stmt]
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                stack.append(child)


def _mentions_sys_path(stmt):
    return any(isinstance(n, ast.Attribute) and n.attr == "path" and isinstance(n.value, ast.Name)
               and n.value.id == "sys" for n in _walk_module_level(stmt))


def _imports_launcher_without_path_setup(tree):
    """True when the first module-level forza_launcher import (also inside try/if) has no earlier
    module-level statement that touches sys.path."""
    path_set = False
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if any(_is_launcher_import(n) for n in _walk_module_level(stmt)):
            return not path_set
        if _mentions_sys_path(stmt):
            path_set = True
    return False


class SingleFileRuns(unittest.TestCase):
    def test_module_level_launcher_imports_set_up_the_path(self):
        bad = []
        for f in sorted(HERE.glob("test_*.py")):
            text = f.read_text(encoding="utf-8")
            if _imports_launcher_without_path_setup(ast.parse(text)):
                bad.append(f.name)
        self.assertEqual(bad, [], "these import forza_launcher without putting launcher/ on sys.path, so they "
                                  "fail when run as a single file from the repository root")

    def test_the_rule_catches_a_file_without_path_setup(self):
        imp = "from forza_launcher import game\n"
        bad = {
            "plain": "import unittest\n" + imp,
            "comment only": "import sys\n# sys.path.insert(0, 'x')\n" + imp,
            "docstring only": '"""sys.path.insert(0, x)"""\n' + imp,
            "inside a function": "import sys\ndef f():\n    sys.path.insert(0, 'x')\n" + imp,
            "after the import": imp + "import sys\nsys.path.insert(0, 'x')\n",
            "in try": "try:\n    " + imp + "except ImportError:\n    pass\n",
            "in if": "import sys\nif True:\n    " + imp,
        }
        for name, text in bad.items():
            with self.subTest(name):
                self.assertTrue(_imports_launcher_without_path_setup(ast.parse(text)))
        good = {
            "insert": "import sys\nsys.path.insert(0, 'x')\n" + imp,
            "append": "import sys\nsys.path.append('x')\n" + imp,
            "in try": "import sys\nsys.path.insert(0, 'x')\ntry:\n    " + imp + "except ImportError:\n    pass\n",
            "no launcher import": "import unittest\n",
        }
        for name, text in good.items():
            with self.subTest(name):
                self.assertFalse(_imports_launcher_without_path_setup(ast.parse(text)))


if __name__ == "__main__":
    unittest.main()
