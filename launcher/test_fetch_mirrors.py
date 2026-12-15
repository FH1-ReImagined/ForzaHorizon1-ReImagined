"""Pinned downloads with several addresses (#981): order, the SHA-256 check at every address, the
cache, and the message when none works. No network."""
import errno
import hashlib
import http.client
import io
from pathlib import Path
import ssl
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
        with self.assertRaises(fetch.ChecksumError) as caught:
            self.fetch_with({FIRST: b"tampered", SECOND: b"also tampered"})
        self.assertIsInstance(caught.exception, RuntimeError)  # what callers caught before
        self.assertIn("Expected SHA-256 " + DIGEST, str(caught.exception))
        self.assertFalse((self.cache / "sdk.zip").exists())
        self.assertFalse((self.cache / "sdk.zip.part").exists())

    def test_wrong_bytes_after_a_404_are_refused(self):
        with self.assertRaises(HTTPError) as caught:  # the first address's error
            self.fetch_with({FIRST: not_found(FIRST), SECOND: b"tampered"})
        self.assertIn(f"{SECOND}: not the pinned file (SHA-256 differs)", caught.exception.detail)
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
        self.assertIs(caught.exception, first)  # the original error: its kind still picks the advice
        self.assertEqual(caught.exception.server.asked, [FIRST, SECOND])
        log = Path(self.cache, "logs", "launcher.log")
        text = errors.message(caught.exception, "build", log, "Downloading the ReXGlue SDK (122 MB)")
        self.assertIn("Download: sdk.zip (host: mirror.invalid)", text)
        self.assertIn(f"Could not download sdk.zip from any of its 2 addresses:\n  {FIRST}: HTTP 404 Not Found\n"
                      f"  {SECOND}: HTTP 404 Not Found", text)
        self.assertIn("This is a download problem, not a problem with your game files", text)
        self.assertIn(str(self.cache / "sdk.zip"), text)
        self.assertIn(f"Launcher log: {log}\nLog folder: {log.parent}", text)
        self.assertIn("Check for a launcher update", text)

    def test_the_advice_follows_the_first_address(self):
        # The first address times out, the second (known to be gone) is a 404: the advice is
        # about the connection, not "unavailable at that address".
        timeout = URLError(TimeoutError("timed out"))
        with self.assertRaises(URLError) as caught:
            self.fetch_with({FIRST: timeout, SECOND: not_found(SECOND)})
        self.assertIs(caught.exception, timeout)
        text = errors.message(caught.exception, "build", self.cache / "logs" / "launcher.log")
        self.assertIn("Check your connection", text)
        self.assertNotIn("unavailable at that address", text)
        self.assertIn(f"{SECOND}: HTTP 404 Not Found", text)

    def test_more_network_errors_fall_back(self):
        def read_fails(error):
            class Broken(Response):
                def read(self, n=-1):
                    raise error
            return Broken(b"")
        for answer in (ssl.SSLError("bad record mac"), fetch.CertificateError("not verified"),
                       read_fails(http.client.IncompleteRead(b"abc", 10)),
                       read_fails(OSError(errno.EHOSTUNREACH, "No route to host")),
                       read_fails(OSError(errno.ENETDOWN, "Network is down"))):
            for f in self.cache.iterdir():
                f.unlink()
            path, server = self.fetch_with({FIRST: answer, SECOND: GOOD})
            self.assertEqual(server.asked, [FIRST, SECOND], answer)
            self.assertEqual(path.read_bytes(), GOOD)

    def test_a_malformed_content_length_is_only_a_progress_problem(self):
        response = Response(GOOD)
        response.headers = {"Content-Length": "12, 12"}
        path, server = self.fetch_with({FIRST: response})
        self.assertEqual(path.read_bytes(), GOOD)

    def test_416_with_a_complete_part_is_checked_and_with_no_part_is_an_error(self):
        (self.cache / "sdk.zip.part").write_bytes(GOOD)
        path, server = self.fetch_with({FIRST: HTTPError(FIRST, 416, "Range Not Satisfiable", {}, None)})
        self.assertEqual(path.read_bytes(), GOOD)
        path.unlink()
        # No part: a 416 is just an HTTP error, and the next address is asked.
        path, server = self.fetch_with({FIRST: HTTPError(FIRST, 416, "Range Not Satisfiable", {}, None),
                                        SECOND: GOOD})
        self.assertEqual(server.asked, [FIRST, SECOND])
        self.assertEqual(path.read_bytes(), GOOD)

    def test_416_with_a_wrong_part_gets_a_whole_download(self):
        (self.cache / "sdk.zip.part").write_bytes(b"wrong but long enough")

        def first(req):
            if req.get_header("Range"):
                raise HTTPError(FIRST, 416, "Range Not Satisfiable", {}, None)
            return Response(GOOD)
        path, server = self.fetch_with({FIRST: first})
        self.assertEqual(server.asked, [FIRST, FIRST])
        self.assertEqual(path.read_bytes(), GOOD)

    def test_an_address_that_ignores_range_starts_over(self):
        (self.cache / "sdk.zip.part").write_bytes(b"XXXX")
        path, server = self.fetch_with({FIRST: GOOD})  # status 200 to the Range request
        self.assertEqual(server.asked, [FIRST])
        self.assertEqual(path.read_bytes(), GOOD)

    def test_cancel_between_addresses(self):
        with self.assertRaises(fetch.Cancelled) as caught:
            self.fetch_with({FIRST: not_found(FIRST), SECOND: AssertionError("not asked")},
                            cancelled=lambda: True)
        self.assertEqual(caught.exception.server.asked, [FIRST])

    def test_cancel_before_a_whole_download_again(self):
        (self.cache / "sdk.zip.part").write_bytes(b"XXXXXXXX")
        calls = iter((False, True))  # the chunk of the resumed download, then before starting over
        with self.assertRaises(fetch.Cancelled) as caught:
            self.fetch_with({FIRST: lambda req: Response(GOOD[8:], status=206)}, cancelled=lambda: next(calls))
        self.assertEqual(caught.exception.server.asked, [FIRST])


class SingleAddressMessageTests(unittest.TestCase):
    def test_a_wrong_checksum_names_the_file_and_says_it_is_a_download_problem(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(fetch.pins.DOWNLOADS, {"test-one": (FIRST, DIGEST, "zip")}), \
                patch.object(fetch, "urlopen", return_value=Response(b"tampered")):
            with self.assertRaises(fetch.ChecksumError) as caught:
                fetch.download("test-one", Path(directory))
            log = Path(directory).resolve() / "logs" / "launcher.log"  # absolute, this OS's form
            text = errors.message(caught.exception, "build", log)
            self.assertIn("Expected SHA-256 " + DIGEST, text)
            self.assertIn(f"Could not download sdk.zip from its address:\n  {FIRST}: not the pinned file", text)
            self.assertIn("This is a download problem, not a problem with your game files", text)
            self.assertIn(str(Path(directory) / "sdk.zip"), text)
            self.assertTrue(text.endswith(f"Launcher log: {log}\nLog folder: {log.parent}"), text)
        self.assertNotIn("Log folder:", errors.message(caught.exception, "build", "launcher.log"))

    def test_the_log_folder_keeps_the_log_lines_spelling(self):
        # Windows paths as the launcher passes them (paths.launcher_log() on Windows), checked
        # with ntpath on any OS: the folder is absolute, with one separator between parts.
        import ntpath
        from types import SimpleNamespace
        error = fetch.ChecksumError("sdk.zip: wrong")
        error.resource_name, error.resource_host = "sdk.zip", "github.com"
        for log, folder in ((r"C:\Users\Player\AppData\Roaming\ForzaReImagined\launcher.log",
                             r"C:\Users\Player\AppData\Roaming\ForzaReImagined"),
                            (r"D:\launcher.log", "D:\\")):
            with patch.object(errors, "os", SimpleNamespace(path=ntpath)):
                text = errors.message(error, "build", log)
            self.assertTrue(text.endswith(f"Launcher log: {log}\nLog folder: {folder}"), text)
            self.assertNotIn("\\\\", text.rsplit("Log folder: ", 1)[1])


class PinTests(unittest.TestCase):
    def test_every_address_of_a_pin_is_https_and_ends_in_the_cached_name(self):
        for name in pins.DOWNLOADS:
            urls = pins.urls(name)
            self.assertTrue(urls, name)
            self.assertEqual(len(set(urls)), len(urls), name)
            for url in urls:
                self.assertIsInstance(url, str, name)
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

    OWN = "https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/releases/download/"
    COPIES = {  # name -> (release holding our copy, publisher's address)
        "llvm-linux": ("llvm-mirror-23.1.3", "https://github.com/llvm/llvm-project/releases/download/"
                       "llvmorg-23.1.3/LLVM-23.1.3-Linux-X64.tar.xz"),
        "llvm-windows": ("llvm-mirror-23.1.3", "https://github.com/llvm/llvm-project/releases/download/"
                         "llvmorg-23.1.3/clang+llvm-23.1.3-x86_64-pc-windows-msvc.tar.xz"),
        "cmake-linux": ("toolchain-mirror-1", "https://github.com/Kitware/CMake/releases/download/"
                        "v4.4.4/cmake-4.4.4-linux-x86_64.tar.gz"),
        "cmake-windows": ("toolchain-mirror-1", "https://github.com/Kitware/CMake/releases/download/"
                          "v4.4.4/cmake-4.4.4-windows-x86_64.zip"),
        "ninja-linux": ("toolchain-mirror-1", "https://github.com/ninja-build/ninja/releases/download/"
                        "v1.13.2/ninja-linux.zip"),
        "ninja-windows": ("toolchain-mirror-1", "https://github.com/ninja-build/ninja/releases/download/"
                          "v1.13.2/ninja-win.zip"),
        "xwin-windows": ("toolchain-mirror-1", "https://github.com/Jake-Shadle/xwin/releases/download/"
                         "0.10.0/xwin-0.10.0-x86_64-pc-windows-msvc.tar.gz"),
        "openxr-loader-windows": ("toolchain-mirror-1", "https://github.com/KhronosGroup/OpenXR-SDK-Source/"
                                  "releases/download/release-1.1.62/openxr_loader_windows-1.1.62.zip"),
    }

    def test_the_toolchain_files_have_the_publishers_address_first_and_our_copy_second(self):
        for name, (tag, upstream) in self.COPIES.items():
            self.assertEqual(pins.urls(name), (upstream, self.OWN + tag + "/" + upstream.rsplit("/", 1)[1]), name)

    def test_the_mirror_releases_are_prereleases_named_for_what_they_hold(self):
        self.assertEqual({tag for tag, _ in self.COPIES.values()},
                         {pins.TOOLCHAIN_MIRROR_TAG, pins.LLVM_MIRROR_TAG})
        self.assertEqual(pins.LLVM_MIRROR_TAG, "llvm-mirror-" + pins.LLVM_VERSION)
        for tag in (pins.TOOLCHAIN_MIRROR_TAG, pins.LLVM_MIRROR_TAG):
            self.assertFalse(tag.startswith("v"), tag)  # discord-release.yml and the updater only see v* tags

    def test_files_whose_license_does_not_allow_a_copy_keep_one_address(self):
        # Microsoft's Visual C++ redistributable, NVIDIA's DLSS runtime and license (dlss.py) and
        # Real-ESRGAN (demo media and a Microsoft DLL in the zips) are not hosted by the project.
        from forza_launcher import dlss  # noqa: F401  (adds the dlss-* pins)
        for name in ("vc-redist-x64", "dlss-runtime-windows", "dlss-license",
                     "realesrgan-linux", "realesrgan-windows", "realesrgan-macos"):
            self.assertEqual(len(pins.urls(name)), 1, name)
            self.assertNotIn("FH1-ReImagined", pins.urls(name)[0], name)

    def test_a_copy_is_fetched_when_the_publishers_file_is_gone(self):
        # Through fetch.download with the real pin of ninja-linux and an urlopen that answers per
        # address: no network. Another pin's bytes are not needed: the digest is patched in.
        upstream, copy = pins.urls("ninja-linux")
        entry = pins.DOWNLOADS["ninja-linux"]
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(pins.DOWNLOADS, {"ninja-linux": (entry[0], DIGEST, entry[2])}):
            server = Server({upstream: not_found(upstream), copy: GOOD})
            with patch.object(fetch, "urlopen", side_effect=server):
                path = fetch.download("ninja-linux", Path(tmp))
            self.assertEqual(server.asked, [upstream, copy])
            self.assertEqual(path.name, "ninja-linux.zip")
            self.assertEqual(path.read_bytes(), GOOD)


if __name__ == "__main__":
    unittest.main()
