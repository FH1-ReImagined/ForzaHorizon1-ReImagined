"""Pinned downloads. Every archive is checked against its sha256 before it is unpacked."""

LLVM_VERSION = "23.1.3"
MIN_SYSTEM_CLANG = 21   # the project is tested with 23; older than 21 lacks C++23 library parts
CMAKE_VERSION = "4.4.4"
NINJA_VERSION = "1.13.2"
XWIN_VERSION = "0.10.0"
# Oldest VC++ runtime the game runs on: it is built with MSVC's STL 14.40+, whose constexpr std::mutex crashes on older.
VC_RUNTIME_FLOOR = (14, 40)
SDK_TAG = "nightly-20261002-bd833a2a"
SDK_VERSION = "0.10.0.24"
_GH = "https://github.com"
# This project's own copies of pinned files that their publisher no longer serves: assets of a
# release in the game's repository (#981).
_OWN = f"{_GH}/FH1-ReImagined/ForzaHorizon1-ReImagined/releases/download"
SDK_MIRROR_TAG = f"sdk-base-{SDK_VERSION}"
_SDK_ZIP = f"rexglue-sdk-{SDK_VERSION}-dev.gbd833a2-linux-amd64.zip"
# Copies of the other pinned files whose licenses allow it (#985): the publisher's address stays
# first (the official file, and no load on this repository), the project's copy is the second one.
# The pre-releases hold the unmodified files and their license texts. Not copied: the Visual C++
# redistributable and the NVIDIA DLSS runtime (their licenses do not allow a copy here) and
# Real-ESRGAN (its archives carry third-party demo media and a Microsoft runtime DLL).
TOOLCHAIN_MIRROR_TAG = "toolchain-mirror-1"
LLVM_MIRROR_TAG = f"llvm-mirror-{LLVM_VERSION}"


def _with_copy(url: str, tag: str) -> tuple:
    """(the publisher's address, the project's copy of the same file under release tag)."""
    return (url, f"{_OWN}/{tag}/{url.rsplit('/', 1)[1]}")


# name -> (url, sha256, kind). The portable toolchains are official release archives.
# url can also be a tuple of addresses of the same file, tried in that order (urls()): each one's
# download must match the sha256, and all of them end in the same file name (the cache's name).
DOWNLOADS = {
    "llvm-linux": (
        _with_copy(f"{_GH}/llvm/llvm-project/releases/download/llvmorg-{LLVM_VERSION}/LLVM-{LLVM_VERSION}-Linux-X64.tar.xz", LLVM_MIRROR_TAG),
        "ca9fe385a5d9e2d88132dc0e23a00e9f87f38fa75f67207b5e457d208e71d013", "tar"),
    "llvm-windows": (
        _with_copy(f"{_GH}/llvm/llvm-project/releases/download/llvmorg-{LLVM_VERSION}/clang+llvm-{LLVM_VERSION}-x86_64-pc-windows-msvc.tar.xz", LLVM_MIRROR_TAG),
        "9ee6a2192fbb30c776415af529927f76ca6b5d1d55699bb1315f9878e610b5b8", "tar"),
    "cmake-linux": (
        _with_copy(f"{_GH}/Kitware/CMake/releases/download/v{CMAKE_VERSION}/cmake-{CMAKE_VERSION}-linux-x86_64.tar.gz", TOOLCHAIN_MIRROR_TAG),
        "e5bb807f7728cb60cd8b27ebc97a2edb469b68655f21e844a600c3575b76f5bb", "tar"),
    "cmake-windows": (
        _with_copy(f"{_GH}/Kitware/CMake/releases/download/v{CMAKE_VERSION}/cmake-{CMAKE_VERSION}-windows-x86_64.zip", TOOLCHAIN_MIRROR_TAG),
        "bace36e94b31c68ab6fa295f26dfa11219e0701cf7c94b0284a7d1cb13dac536", "zip"),
    "ninja-linux": (
        _with_copy(f"{_GH}/ninja-build/ninja/releases/download/v{NINJA_VERSION}/ninja-linux.zip", TOOLCHAIN_MIRROR_TAG),
        "5749cbc4e668273514150a80e387a957f933c6ed3f5f11e03fb30955e2bbead6", "zip"),
    "ninja-windows": (
        _with_copy(f"{_GH}/ninja-build/ninja/releases/download/v{NINJA_VERSION}/ninja-win.zip", TOOLCHAIN_MIRROR_TAG),
        "07fc8261b42b20e71d1720b39068c2e14ffcee6396b76fb7a795fb460b78dc65", "zip"),
    "xwin-windows": (
        _with_copy(f"{_GH}/Jake-Shadle/xwin/releases/download/{XWIN_VERSION}/xwin-{XWIN_VERSION}-x86_64-pc-windows-msvc.tar.gz", TOOLCHAIN_MIRROR_TAG),
        "96e83665ef5c1406aabd0be603a8d08e67e604f36fda630b6807ee948a614e26", "tar"),
    # The ReXGlue SDK nightly the project's patches are made for (BSD-3-Clause). Upstream deleted
    # that nightly release (#981): the project's copy of the same file (release SDK_MIRROR_TAG,
    # with the SDK's LICENSE) comes first; upstream's address stays as the second.
    "sdk-linux": (
        (f"{_OWN}/{SDK_MIRROR_TAG}/{_SDK_ZIP}",
         f"{_GH}/rexglue/rexglue-sdk/releases/download/{SDK_TAG}/{_SDK_ZIP}"),
        "0a56565221a4e75f91fc71f787d9299a0d0298127b970c8a88a292f8d3a3befe", "zip"),
    # The OpenXR loader for the VR setting on Windows (docs/vr.md, "Packaging"): Khronos'
    # OpenXR-SDK-Source release 1.1.62 (Apache-2.0); x64/bin/openxr_loader.dll goes into the
    # Windows SDK overlay's bin/, which the launcher copies next to forza.exe. CI only.
    "openxr-loader-windows": (
        _with_copy(f"{_GH}/KhronosGroup/OpenXR-SDK-Source/releases/download/release-1.1.62/openxr_loader_windows-1.1.62.zip", TOOLCHAIN_MIRROR_TAG),
        "800ec772e2f9448a26ab9f579f4914d984346dd9d0d7c007841abe21d2c8ff2f", "zip"),
    # The Microsoft Visual C++ 2015-2022 x64 redistributable 14.44.35211.0 that the Windows installer
    # bundles (installer.iss). CI only (release.yml, through ci_fetch.py), which also checks Microsoft's
    # Authenticode signature. The versioned download is where https://aka.ms/vs/17/release/vc_redist.x64.exe
    # led on 2026-12-22; Microsoft's path names the file's SHA-256. Microsoft moved the same file (same
    # SHA-256) to this path in December 2026, and the path of 2026-10-28 (.../pr/990c720a-...) then
    # gave CI another file, which the checksum refused. To update: follow that aka.ms link,
    # take the URL it redirects to, and the SHA-256 of the file (the path's hash, checked by
    # test_vc_redist_pin.py); and its file version in VC_REDIST_VERSION below.
    "vc-redist-x64": (
        "https://download.visualstudio.microsoft.com/download/pr/ced55bd0-7b56-4221-832d-ba87f2f40e8c/"
        "CC0FF0EB1DC3F5188AE6300FAEF32BF5BEEBA4BDD6E8E445A9184072096B713B/VC_redist.x64.exe",
        "cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b", "file"),
    # Make HD pack's upscaler (#384, hd_pack.py): Real-ESRGAN's ncnn-Vulkan build with its models,
    # from the official Real-ESRGAN v0.2.5.0 release (program MIT, models BSD-3-Clause). The
    # release predates GitHub's asset digests: the hashes match nixpkgs' realesrgan-ncnn-vulkan
    # (the Linux archive's contents) and other projects' pins of the same files.
    "realesrgan-linux": (
        f"{_GH}/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-ubuntu.zip",
        "e5aa6eb131234b87c0c51f82b89390f5e3e642b7b70f2b9bbe95b6a285a40c96", "zip"),
    "realesrgan-windows": (
        f"{_GH}/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-windows.zip",
        "abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d", "zip"),
    "realesrgan-macos": (
        f"{_GH}/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-macos.zip",
        "e0ad05580abfeb25f8d8fb55aaf7bedf552c375b5b4d9bd3c8d59764d2cc333a", "zip"),
}

# The version of the "vc-redist-x64" file above; build_installer.ps1 checks it against the file's own version and
# that it is not below VC_RUNTIME_FLOOR, the version Setup updates an older installed runtime to reach (#1028).
VC_REDIST_VERSION = "14.44.35211.0"

# Rough download sizes in MB, for the confirmation text.
SIZES_MB = {"llvm-linux": 2016, "llvm-windows": 901, "cmake-linux": 65, "cmake-windows": 54,
            "ninja-linux": 1, "ninja-windows": 1, "xwin-windows": 3, "sdk-linux": 122,
            "realesrgan-linux": 45, "realesrgan-windows": 44, "realesrgan-macos": 50}


def urls(name: str) -> tuple:
    """The addresses of a pinned download, in the order they are tried."""
    url = DOWNLOADS[name][0]
    return (url,) if isinstance(url, str) else tuple(url)


MS_LICENSE_URL = "https://go.microsoft.com/fwlink/?LinkId=2086102"
