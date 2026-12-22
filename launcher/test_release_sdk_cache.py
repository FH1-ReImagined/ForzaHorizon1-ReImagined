"""A release tag (v*) builds the SDK overlays fresh (#354): no actions/cache step of the release workflow may
restore (or save) a cache on such a tag. Pull requests and runs by hand keep the cache.
Run: python3 -m unittest launcher/test_release_sdk_cache.py"""
import re
import unittest
from pathlib import Path

RELEASE_YML = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "release.yml"
NOT_ON_A_RELEASE_TAG = "${{ !startsWith(github.ref, 'refs/tags/v') }}"


def cache_steps(text):
    """(job, step text) for every step that uses actions/cache (also actions/cache/restore and /save)."""
    found = []
    jobs = text[text.index("\njobs:\n"):]
    for job in re.split(r"(?m)^(?=  [A-Za-z_][A-Za-z0-9_-]*:[ \t]*(?:#.*)?$)", jobs):
        name = job.split(":", 1)[0].strip()
        for step in re.split(r"(?m)^(?=      - )", job):
            if re.search(r"(?m)^\s*(?:- )?uses: actions/cache(?:/restore|/save)?@", step):
                found.append((name, step))
    return found


class FreshOverlayOnReleaseTags(unittest.TestCase):
    def test_no_cache_step_runs_on_a_release_tag(self):
        steps = cache_steps(RELEASE_YML.read_text(encoding="utf-8"))
        self.assertEqual(sorted(job for job, _ in steps), ["sdk-linux", "sdk-windows"])
        for job, step in steps:
            condition = re.search(r"(?m)^\s*(?:- )?if: (.+)$", step)
            self.assertIsNotNone(condition, f"{job}: its cache step has no if:")
            self.assertEqual(condition.group(1).strip(), NOT_ON_A_RELEASE_TAG, job)

    def test_the_build_runs_when_the_cache_step_is_skipped(self):
        # a skipped cache step has no cache-hit output, so every step that tests it must build when it is not 'true'
        text = RELEASE_YML.read_text(encoding="utf-8")
        tests = re.findall(r"steps\.cache\.outputs\.cache-hit\s*([!=]=)\s*'([a-z]+)'", text)
        self.assertTrue(tests)
        self.assertEqual(set(tests), {("!=", "true")})


if __name__ == "__main__":
    unittest.main()
