"""Every launcher test file must also run by itself from the repository root (python3 -m unittest
launcher/test_X.py, as tools/prerelease.sh does), not only under discover, which puts launcher/ on the path.
A file that imports forza_launcher at module level has to set up the import path itself."""
import ast
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _imports_launcher_at_top(tree):
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[0] == "forza_launcher":
            return True
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "forza_launcher" for a in node.names):
            return True
    return False


def _sets_path_itself(text):
    return "sys.path" in text


class SingleFileRuns(unittest.TestCase):
    def test_module_level_launcher_imports_set_up_the_path(self):
        bad = []
        for f in sorted(HERE.glob("test_*.py")):
            text = f.read_text(encoding="utf-8")
            if _imports_launcher_at_top(ast.parse(text)) and not _sets_path_itself(text):
                bad.append(f.name)
        self.assertEqual(bad, [], "these import forza_launcher without putting launcher/ on sys.path, so they "
                                  "fail when run as a single file from the repository root")

    def test_the_rule_catches_a_file_without_path_setup(self):
        text = "import unittest\nfrom forza_launcher import game\n"
        self.assertTrue(_imports_launcher_at_top(ast.parse(text)) and not _sets_path_itself(text))
        ok = "import sys\nsys.path.insert(0, 'x')\nfrom forza_launcher import game\n"
        self.assertFalse(_imports_launcher_at_top(ast.parse(ok)) and not _sets_path_itself(ok))


if __name__ == "__main__":
    unittest.main()
