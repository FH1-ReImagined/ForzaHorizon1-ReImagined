"""What a tag's GitHub release is: a normal release, a pre-release or a test release.

The publish job of .github/workflows/release.yml asks this before it creates a release:

    python launcher/packaging/release_kind.py v0.4.5          ->  release
    python launcher/packaging/release_kind.py v0.5.0-rc.1     ->  prerelease
    python launcher/packaging/release_kind.py v0.4.5-test.1   ->  test

- release: only vMAJOR.MINOR.PATCH. The only tags whose release may become GitHub's "latest", the one
  that installed launchers (updater.py: /releases/latest), the website's download links and the
  README's badge follow.
- prerelease: every other tag. GitHub never makes a pre-release "latest", so no installed launcher
  sees it, whatever its name says. updater.version_key also takes "v1.2.3+anything" as 1.2.3: such a
  tag must never be a full release, and is not one here.
- test: vMAJOR.MINOR.PATCH-test.N, a build of the release files to try them (the RecompLauncher run of
  #1012). A pre-release that the Discord post skips (discord-release.yml), named so nobody takes it
  for a version. Delete it, and its tag, when the test is over.
"""
import re
import sys

_NUMBER = r"(?:0|[1-9][0-9]*)"  # ASCII digits only: \d would also take other scripts' digits
STABLE = re.compile(rf"v{_NUMBER}\.{_NUMBER}\.{_NUMBER}")
TEST = re.compile(rf"v{_NUMBER}\.{_NUMBER}\.{_NUMBER}-test\.{_NUMBER}")


def kind(tag: str) -> str:
    if STABLE.fullmatch(tag):
        return "release"
    if TEST.fullmatch(tag):
        return "test"
    return "prerelease"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: release_kind.py TAG")
    print(kind(sys.argv[1]))
