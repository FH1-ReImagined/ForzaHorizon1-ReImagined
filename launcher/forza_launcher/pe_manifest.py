"""Whether a Windows program asks for the UTF-8 code page in its application manifest (#1040).

A forza.exe built by this launcher carries `<activeCodePage>UTF-8</activeCodePage>` (forza-recomp/resources/
forza.manifest): from Windows 10 version 1903 (and Wine 7.7) on it then reads paths with any letters. One built by
an earlier launcher does not, and cannot start from a folder whose path has letters outside the PC's code page.
Only the exe's resource directory is read (a few kilobytes of a file of hundreds of megabytes), on any OS, with the
standard library; tools/pe_resources.py is the full reader the build checks use."""
import os
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

RT_MANIFEST = 24
PROCESS_MANIFEST_ID = 1          # CREATEPROCESS_MANIFEST_RESOURCE_ID: the one Windows reads for an .exe
MAX_MANIFEST = 1 << 20           # a manifest is a few kilobytes; anything bigger is not read
# Windows reads activeCodePage only in this namespace (the element's own xmlns, or a prefix bound to it)
ACTIVE_CODE_PAGE = "{http://schemas.microsoft.com/SMI/2019/WindowsSettings}activeCodePage"
_DECLARATION = re.compile(r"^\s*<\?xml[^>]*\?>")
_MEMO = {}


class _Image:
    """A PE file read by RVA, one small piece at a time."""

    def __init__(self, f):
        self.f = f
        head = self.read_at(0, 64)
        if head[:2] != b"MZ":
            raise ValueError("not a PE file (no MZ header)")
        pe, = struct.unpack_from("<I", head, 0x3C)
        if self.read_at(pe, 4) != b"PE\0\0":
            raise ValueError("not a PE file (no PE signature)")
        sections, = struct.unpack("<H", self.read_at(pe + 6, 2))
        optional_size, = struct.unpack("<H", self.read_at(pe + 20, 2))
        optional = pe + 24
        magic, = struct.unpack("<H", self.read_at(optional, 2))
        directories = optional + (112 if magic == 0x20B else 96)          # PE32+ or PE32
        self.rsrc, _size = struct.unpack("<II", self.read_at(directories + 2 * 8, 8))
        table = self.read_at(optional + optional_size, 40 * sections)
        self.sections = []
        for i in range(sections):
            vsize, vaddr, raw_size, raw_ptr = struct.unpack_from("<IIII", table, 40 * i + 8)
            self.sections.append((vaddr, max(vsize, raw_size), raw_ptr))

    def read_at(self, offset, size):
        self.f.seek(offset)
        data = self.f.read(size)
        if len(data) != size:
            raise ValueError("the file ends early")
        return data

    def read_rva(self, rva, size):
        for vaddr, length, raw_ptr in self.sections:
            if vaddr <= rva < vaddr + length:
                return self.read_at(rva - vaddr + raw_ptr, size)
        raise ValueError(f"RVA {rva:#x} is in no section")

    def entries(self, directory):
        named, ids = struct.unpack("<HH", self.read_rva(self.rsrc + directory + 12, 4))
        if named + ids > 4096:
            raise ValueError("resource directory too large")
        data = self.read_rva(self.rsrc + directory + 16, 8 * (named + ids))
        for i in range(named + ids):
            name, target = struct.unpack_from("<II", data, 8 * i)
            yield (None if name & 0x80000000 else name), target


def process_manifests(path) -> list:
    """The bytes of each RT_MANIFEST resource 1 of the exe at `path` (one per language; normally one), [] when it has
    none. Raises OSError or ValueError when the file cannot be read as a PE file."""
    with open(path, "rb") as f:
        image = _Image(f)
        if not image.rsrc:
            return []
        found = []
        for rtype, names in image.entries(0):
            if rtype != RT_MANIFEST or not names & 0x80000000:
                continue
            for name, languages in image.entries(names & 0x7FFFFFFF):
                if name != PROCESS_MANIFEST_ID or not languages & 0x80000000:
                    continue
                for _language, leaf in image.entries(languages & 0x7FFFFFFF):
                    if leaf & 0x80000000:
                        continue
                    data_rva, size = struct.unpack("<II", image.read_rva(image.rsrc + leaf, 8))
                    if size > MAX_MANIFEST:
                        raise ValueError("manifest too large")
                    found.append(image.read_rva(data_rva, size))
        return found


def manifest_text(data: bytes) -> str:
    """A manifest's text: UTF-8 (with or without its BOM), or UTF-16 with a BOM."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    return data.decode("utf-8-sig", "replace")


def asks_utf8(text: str) -> bool:
    """The manifest sets the UTF-8 active code page: an activeCodePage element of the 2019 WindowsSettings namespace
    holding UTF-8. One in another namespace, or inside a comment, Windows does not read; nor a manifest that is no
    XML (Windows would not start that exe at all)."""
    try:
        root = ET.fromstring(_DECLARATION.sub("", text, count=1))    # (its encoding= is of the bytes, gone here)
    except ET.ParseError:
        return False
    return any(e.tag == ACTIVE_CODE_PAGE and (e.text or "").strip().upper() == "UTF-8" for e in root.iter())


def utf8_code_page(path):
    """True when the exe at `path` asks for the UTF-8 code page in its manifest, False when it does not (no manifest,
    or one without it), None when the file cannot be read as a PE file. Remembered per file, size and time."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (str(Path(path)), st.st_size, st.st_mtime_ns)
    if key in _MEMO:
        return _MEMO[key]
    try:
        result = any(asks_utf8(manifest_text(m)) for m in process_manifests(path))
    except (OSError, ValueError, struct.error):
        result = None
    _MEMO[key] = result
    return result
