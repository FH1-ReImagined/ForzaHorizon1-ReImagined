"""Which tags make a normal release, and that test tags stay pre-releases nobody is updated to."""
import importlib.util
import re
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SCRIPT = HERE / "packaging" / "release_kind.py"
sys.path.insert(0, str(HERE))

from forza_launcher import updater  # noqa: E402

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release_kind = load("release_kind", SCRIPT)
wvi = load("windows_version_info", HERE / "packaging" / "windows_version_info.py")

RELEASES = ("v0.4.4", "v0.4.5", "v1.0.0", "v10.20.30")
TESTS = ("v0.4.5-test.1", "v0.4.5-test.2", "v1.0.0-test.10")
PRERELEASES = ("v0.5.0-rc.1", "v0.4.5+test.1", "v0.4.5+1", "v0.4.5-test", "v0.4.5-test.01", "v0.4.5-test.1x",
               "v0.4.5.1", "v01.4.5", "v0.4", "0.4.5", "vtest", "v0.4.5-TEST.1", "v0.4.5 ")


def workflow(name):
    return (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")


class Kind(unittest.TestCase):
    def test_kinds(self):
        for tag in RELEASES:
            self.assertEqual(release_kind.kind(tag), "release", tag)
        for tag in TESTS:
            self.assertEqual(release_kind.kind(tag), "test", tag)
        for tag in PRERELEASES:
            self.assertEqual(release_kind.kind(tag), "prerelease", tag)

    def test_every_tag_an_installed_launcher_would_take_is_a_release_or_never_latest(self):
        # updater.version_key reads "v0.4.5+anything" as 0.4.5: such a tag must not become "latest".
        for tag in RELEASES + TESTS + PRERELEASES:
            if release_kind.kind(tag) == "release":
                self.assertIsNotNone(updater.version_key(tag), tag)
            elif updater.version_key(tag) is not None:
                # "v1.2.3+build", or a tag without "v", which starts no release run (release.yml: tags v*)
                self.assertTrue("+" in tag or not tag.startswith("v"), tag)
                self.assertEqual(release_kind.kind(tag), "prerelease", tag)

    def test_an_installed_launcher_ignores_a_test_release(self):
        # Even if it were read (it is a pre-release, and /releases/latest never returns one).
        for tag in TESTS:
            with self.assertRaises(updater.UpdateError):
                updater.parse_release({"tag_name": tag, "prerelease": True, "draft": False, "assets": []})
            with self.assertRaises(updater.UpdateError):
                updater.parse_release({"tag_name": tag, "prerelease": False, "draft": False, "assets": []})
            self.assertFalse(updater.Release("v0.4.4", ()).newer_than(tag.removeprefix("v")))

    def test_a_test_build_has_a_windows_version_and_a_zip_name(self):
        for tag in TESTS:
            version = tag.removeprefix("v")
            self.assertEqual(wvi.numeric_version(version)[:3], tuple(map(int, version.split("-")[0].split("."))))
            self.assertRegex(f"ForzaHorizon1-ReImagined-{version}-Windows-x64.zip",
                             r"^ForzaHorizon1-ReImagined-(?P<version>[0-9A-Za-z.+-]+)-Windows-x64\.zip$")

    def test_command_line(self):
        for tag, expected in (("v0.4.5", "release"), ("v0.4.5-test.1", "test"), ("v0.5.0-rc.1", "prerelease")):
            out = subprocess.run([sys.executable, str(SCRIPT), tag], check=True, capture_output=True, text=True)
            self.assertEqual(out.stdout.strip(), expected)
        self.assertNotEqual(subprocess.run([sys.executable, str(SCRIPT)], capture_output=True).returncode, 0)


class Workflows(unittest.TestCase):
    def test_publish_asks_before_it_creates_the_release(self):
        text = workflow("release.yml")
        publish = text.split("\n  publish:\n")[1]
        self.assertIn("if: startsWith(github.ref, 'refs/tags/v')", publish)
        step = publish.split("- name: Release\n")[1]
        ask = step.index('release_kind.py "$GITHUB_REF_NAME"')
        self.assertIn('if [ "$kind" != release ]; then pre=(--prerelease --latest=false); fi', step)
        create = [line for line in step.splitlines() if "gh release create" in line]
        self.assertEqual(len(create), 1)
        self.assertTrue(create[0].rstrip().endswith('"${pre[@]}"'), create[0])
        self.assertLess(ask, step.index("gh release create"))
        # a draft made by hand for such a tag is made a pre-release before the files go up
        edit = [line for line in step.splitlines() if "gh release edit" in line]
        self.assertEqual(len(edit), 2)
        self.assertTrue(edit[0].rstrip().endswith('"${pre[@]}"'), edit[0])
        self.assertLess(step.index("gh release edit"), step.index("gh release upload"))
        # the other edit only adds the code signing policy to notes written by hand (#354)
        self.assertTrue(edit[1].strip().endswith("--notes-file release-notes.md ||"), edit[1])
        # nothing else in the workflow creates, publishes or edits a release
        self.assertEqual(text.count("gh release create"), 1)
        self.assertEqual(text.count("gh release edit"), 2)
        self.assertNotIn("--draft=false", text)
        self.assertNotIn("--latest\n", text)

    def test_discord_skips_test_releases(self):
        text = workflow("discord-release.yml")
        condition = re.search(r"\n    if: (.+)\n", text).group(1)
        self.assertIn("!contains(github.event.release.tag_name, '-test')", condition)
        # the words the condition looks for are in every test tag and in no release tag
        for tag in TESTS + ("v0.4.5-test",):
            self.assertIn("-test", tag)
        for tag in RELEASES:
            self.assertNotIn("-test", tag)
        self.assertIn("types: [published]", text)


if __name__ == "__main__":
    unittest.main()
