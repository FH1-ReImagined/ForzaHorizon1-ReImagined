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


def _is_sys_path(node):
    return (isinstance(node, ast.Attribute) and node.attr == "path" and isinstance(node.value, ast.Name)
            and node.value.id == "sys")


def _is_sys_path_target(node):
    """sys.path itself, or a slice / item of it (sys.path[:0], sys.path[0])."""
    return _is_sys_path(node) or (isinstance(node, ast.Subscript) and _is_sys_path(node.value))


def _changes_sys_path(stmt):
    """True when the statement changes sys.path: a call of insert / append / extend on it, or an assignment
    to it (also augmented, annotated or by slice). Reading it (print, `in`, passing it on) does not count."""
    for n in _walk_module_level(stmt):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr in ("insert", "append", "extend") and _is_sys_path(n.func.value)):
            return True
        targets = []
        if isinstance(n, ast.Assign):
            targets = n.targets
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)):
            targets = [n.target]
        if any(_is_sys_path_target(t) for t in targets):
            return True
    return False


def _imports_launcher_without_path_setup(tree):
    """True when the first module-level forza_launcher import (also inside try/if) has no earlier
    module-level statement that changes sys.path."""
    path_set = False
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if any(_is_launcher_import(n) for n in _walk_module_level(stmt)):
            return not path_set
        if _changes_sys_path(stmt):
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
            "only printed": "import sys\nprint(sys.path)\n" + imp,
            "only a membership test": "import sys\nif 'x' in sys.path:\n    pass\n" + imp,
            "only passed on": "import sys\nx = list(sys.path)\n" + imp,
            "remove is not a set-up": "import sys\nsys.path.remove('x')\n" + imp,
        }
        for name, text in bad.items():
            with self.subTest(name):
                self.assertTrue(_imports_launcher_without_path_setup(ast.parse(text)))
        good = {
            "insert": "import sys\nsys.path.insert(0, 'x')\n" + imp,
            "append": "import sys\nsys.path.append('x')\n" + imp,
            "in try": "import sys\nsys.path.insert(0, 'x')\ntry:\n    " + imp + "except ImportError:\n    pass\n",
            "slice assignment": "import sys\nsys.path[:0] = ['x']\n" + imp,
            "reassign": "import sys\nsys.path = ['x'] + sys.path\n" + imp,
            "augmented": "import sys\nsys.path += ['x']\n" + imp,
            "extend": "import sys\nsys.path.extend(['x'])\n" + imp,
            "insert in a guarded if": "import sys\nif 'x' not in sys.path:\n    sys.path.insert(0, 'x')\n" + imp,
            "insert in try": "import sys\ntry:\n    sys.path.insert(0, 'x')\nexcept Exception:\n    pass\n" + imp,
            "no launcher import": "import unittest\n",
        }
        for name, text in good.items():
            with self.subTest(name):
                self.assertFalse(_imports_launcher_without_path_setup(ast.parse(text)))


if __name__ == "__main__":
    unittest.main()
