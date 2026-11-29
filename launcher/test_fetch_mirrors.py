"""Pinned downloads with several addresses (#981): order, the SHA-256 check at every address, the
cache, and the message when none works. No network."""
import errno
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import errors, fetch, pins

GOOD = b"the pinned archive"
DIGEST = hashlib.sha256(GOOD).hexdigest()
FIRST = "https://mirror.invalid/rel/sdk.zip"
SECOND = "https://upstream.invalid/rel/sdk.zip"


class Response(io.BytesIO):
    def __init__(self, data, status=200):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Length": str(len(data))}


def not_found(url):
    return HTTPError(url, 404, "Not Found", {}, None)


class Server:
    """urlopen stand-in: answers per address; records the addresses asked, in order."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, req, timeout=60):
        self.asked.append(req.full_url)
        answer = self.answers[req.full_url]
        if callable(answer):
            answer = answer(req)
        if isinstance(answer, BaseException):
            raise answer
        return Response(answer) if isinstance(answer, bytes) else answer


class MirrorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)
        pin = patch.dict(fetch.pins.DOWNLOADS, {"test-mirrors": ((FIRST, SECOND), DIGEST, "zip")})
        pin.start()
        self.addCleanup(pin.stop)

    def fetch_with(self, answers, **kw):
        server = Server(answers)
        with patch.object(fetch, "urlopen", side_effect=server):
            try:
                return fetch.download("test-mirrors", self.cache, **kw), server
            except BaseException as e:
                e.server = server
                raise

    def test_first_address_404_falls_back_to_the_next(self):
        path, server = self.fetch_with({FIRST: not_found(FIRST), SECOND: GOOD})
        self.assertEqual(server.asked, [FIRST, SECOND])
        self.assertEqual(path, self.cache / "sdk.zip")
        self.assertEqual(path.read_bytes(), GOOD)

    def test_first_address_that_works_is_the_only_one_asked(self):
        path, server = self.fetch_with({FIRST: GOOD, SECOND: AssertionError("not asked")})
        self.assertEqual(server.asked, [FIRST])
        self.assertEqual(path.read_bytes(), GOOD)

    def test_connection_errors_and_timeouts_fall_back(self):
        for error in (URLError(OSError("Name or service not known")), TimeoutError("timed out"),
                      ConnectionResetError(errno.ECONNRESET, "reset")):
            for f in self.cache.iterdir():
                f.unlink()
            path, server = self.fetch_with({FIRST: error, SECOND: GOOD})
            self.assertEqual(server.asked, [FIRST, SECOND])
            self.assertEqual(path.read_bytes(), GOOD)

    def test_wrong_bytes_from_an_address_are_refused_and_the_next_is_tried(self):
        path, server = self.fetch_with({FIRST: b"<html>not the archive</html>", SECOND: GOOD})
        self.assertEqual(server.asked, [FIRST, SECOND])
        self.assertEqual(path.read_bytes(), GOOD)
        self.assertEqual(fetch.sha256_of(path), DIGEST)

    def test_wrong_bytes_from_every_address_are_refused(self):
        for first, second in ((b"tampered", b"also tampered"), (not_found(FIRST), b"tampered")):
            with self.assertRaises(fetch.ChecksumError) as caught:
                self.fetch_with({FIRST: first, SECOND: second})
            self.assertIsInstance(caught.exception, RuntimeError)  # what callers caught before
            self.assertIn("Expected SHA-256 " + DIGEST, str(caught.exception))
            self.assertFalse((self.cache / "sdk.zip").exists())
            self.assertFalse((self.cache / "sdk.zip.part").exists())

    def test_wrong_part_kept_from_an_earlier_address_gets_a_whole_download(self):
        # The first address breaks off after a wrong first half; the second resumes from it,
        # the result is wrong, so the second address is asked once more from the start.
        def first(req):
            (self.cache / "sdk.zip.part").write_bytes(b"XXXXXXXX")
            raise ConnectionResetError(errno.ECONNRESET, "reset")

        def second(req):
            if req.get_header("Range"):
                return Response(GOOD[8:], status=206)
            return Response(GOOD)
        path, server = self.fetch_with({FIRST: first, SECOND: second})
        self.assertEqual(server.asked, [FIRST, SECOND, SECOND])
        self.assertEqual(path.read_bytes(), GOOD)

    def test_cached_copy_needs_no_network(self):
        (self.cache / "sdk.zip").write_bytes(GOOD)
        path, server = self.fetch_with({})
        self.assertEqual(server.asked, [])
        self.assertEqual(path.read_bytes(), GOOD)

    def test_a_wrong_cached_copy_is_downloaded_again(self):
        (self.cache / "sdk.zip").write_bytes(b"old and wrong")
        path, server = self.fetch_with({FIRST: GOOD})
        self.assertEqual(server.asked, [FIRST])
        self.assertEqual(path.read_bytes(), GOOD)

    def test_cancel_does_not_move_on_to_the_next_address(self):
        big = GOOD * 100000
        with self.assertRaises(fetch.Cancelled) as caught:
            self.fetch_with({FIRST: big, SECOND: AssertionError("not asked")}, cancelled=iter((False, True)).__next__)
        self.assertEqual(caught.exception.server.asked, [FIRST])

    def test_local_errors_are_not_retried_elsewhere(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        with self.assertRaises(OSError) as caught:
            self.fetch_with({FIRST: full, SECOND: AssertionError("not asked")})
        self.assertIs(caught.exception, full)
        self.assertEqual(caught.exception.server.asked, [FIRST])

    def test_every_address_failing_names_the_file_each_address_and_the_log_folder(self):
        first, last = not_found(FIRST), not_found(SECOND)
        with self.assertRaises(HTTPError) as caught:
            self.fetch_with({FIRST: first, SECOND: last})
        self.assertIs(caught.exception, last)  # the original error: its kind still picks the advice
        self.assertEqual(caught.exception.server.asked, [FIRST, SECOND])
        log = Path(self.cache, "logs", "launcher.log")
        text = errors.message(caught.exception, "build", log, "Downloading the ReXGlue SDK (122 MB)")
        self.assertIn("Download: sdk.zip (host: upstream.invalid)", text)
        self.assertIn(f"Could not download sdk.zip from any of its 2 addresses:\n  {FIRST}: HTTP 404 Not Found\n"
                      f"  {SECOND}: HTTP 404 Not Found", text)
        self.assertIn("This is a download problem, not a problem with your game files", text)
        self.assertIn(str(self.cache / "sdk.zip"), text)
        self.assertIn(f"Launcher log: {log}\nLog folder: {log.parent}", text)
        self.assertIn("Check for a launcher update", text)


class PinTests(unittest.TestCase):
    def test_every_address_of_a_pin_is_https_and_ends_in_the_cached_name(self):
        for name in pins.DOWNLOADS:
            urls = pins.urls(name)
            self.assertTrue(urls, name)
            self.assertEqual(len(set(urls)), len(urls), name)
            for url in urls:
                self.assertTrue(url.startswith("https://"), url)
                self.assertEqual(url.rsplit("/", 1)[1], urls[0].rsplit("/", 1)[1], name)

    def test_the_sdk_comes_from_the_projects_release_first_with_the_same_checksum(self):
        urls = pins.urls("sdk-linux")
        self.assertEqual(urls[0], "https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/releases/download/"
                         "sdk-base-0.10.0.24/rexglue-sdk-0.10.0.24-dev.gbd833a2-linux-amd64.zip")
        self.assertEqual(urls[1], "https://github.com/rexglue/rexglue-sdk/releases/download/"
                         "nightly-20261002-bd833a2a/rexglue-sdk-0.10.0.24-dev.gbd833a2-linux-amd64.zip")
        self.assertEqual(pins.DOWNLOADS["sdk-linux"][1],
                         "0a56565221a4e75f91fc71f787d9299a0d0298127b970c8a88a292f8d3a3befe")

    def test_single_address_pins_are_unchanged(self):
        self.assertEqual(pins.urls("cmake-linux"), (pins.DOWNLOADS["cmake-linux"][0],))


if __name__ == "__main__":
    unittest.main()
